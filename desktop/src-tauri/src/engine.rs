//! Le moteur Python du dépôt : le démarrer, savoir s'il répond, lui demander une sauvegarde.

use std::io::{Read, Write};
use std::net::{TcpStream, ToSocketAddrs};
use std::path::PathBuf;
use std::process::{Command, Stdio};
use std::time::Duration;

use serde::Deserialize;
use tauri::Url;

/// Ce que répond `bf app engine`, une fois le moteur prêt.
#[derive(Clone, Deserialize)]
pub struct Engine {
    pub url: Url,
    pub version: String,
    pub projects_dir: PathBuf,
    pub backup_dir: PathBuf,
}

/// Dossier du dépôt, connu à la compilation : l'app est construite sur le Mac qui l'utilise.
fn repo() -> PathBuf {
    let source = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
    source.ancestors().nth(2).unwrap_or(&source).to_path_buf()
}

/// Lance une commande `bf` et renvoie ce qu'elle écrit.
pub fn bf(arguments: &[&str]) -> Result<String, String> {
    let repo = repo();
    let python = repo.join(".venv/bin/python");
    if !python.is_file() {
        return Err(format!(
            "Le dossier {} a été déplacé ou n'est plus installé. Dans le dossier de Brick \
             Factory, lance : uv run bf app install",
            repo.display()
        ));
    }
    let done = Command::new(python)
        .args(["-m", "brick_factory"])
        .args(arguments)
        .current_dir(&repo) // .env y est lu
        .env("PYTHONUTF8", "1")
        .stdin(Stdio::null())
        .output()
        .map_err(|error| format!("Python ne démarre pas : {error}"))?;
    if done.status.success() {
        return Ok(String::from_utf8_lossy(&done.stdout).trim().to_string());
    }
    let errors = String::from_utf8_lossy(&done.stderr);
    let reason = errors.trim().lines().last().unwrap_or("aucune explication");
    Err(reason.to_string())
}

/// Démarre le moteur s'il ne tourne pas, et attend qu'il réponde.
pub fn start() -> Result<Engine, String> {
    let answer = bf(&["app", "engine"])?;
    let line = answer.lines().last().unwrap_or_default();
    serde_json::from_str(line).map_err(|error| format!("réponse inattendue du moteur : {error}"))
}

/// Version du moteur qui répond, ou `None` s'il est arrêté.
pub fn version(url: &Url) -> Option<String> {
    let limit = Duration::from_secs(3);
    let (host, port) = (url.host_str()?, url.port_or_known_default()?);
    let address = (host, port).to_socket_addrs().ok()?.next()?;
    let mut stream = TcpStream::connect_timeout(&address, limit).ok()?;
    stream.set_read_timeout(Some(limit)).ok()?;
    stream.set_write_timeout(Some(limit)).ok()?;
    write!(
        stream,
        "GET /api/health HTTP/1.1\r\nHost: {host}:{port}\r\nConnection: close\r\n\r\n"
    )
    .ok()?;
    let mut answer = String::new();
    stream.take(64 * 1024).read_to_string(&mut answer).ok()?;
    parse_version(&answer)
}

fn parse_version(answer: &str) -> Option<String> {
    let (_, body) = answer.split_once("\r\n\r\n")?;
    let data: serde_json::Value = serde_json::from_str(body).ok()?;
    if data["app"] != "brick-factory" {
        return None;
    }
    Some(data["version"].as_str()?.to_string())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reads_only_our_engine() {
        let ours = "HTTP/1.1 200 OK\r\n\r\n{\"app\":\"brick-factory\",\"version\":\"1.0.0\"}";
        assert_eq!(parse_version(ours).as_deref(), Some("1.0.0"));
        assert_eq!(
            parse_version("HTTP/1.1 200 OK\r\n\r\n{\"version\":\"1\"}"),
            None
        );
        assert_eq!(parse_version("HTTP/1.1 200 OK\r\n\r\n<html>"), None);
        assert_eq!(parse_version(""), None);
    }

    #[test]
    fn finds_the_repository() {
        assert!(repo().join("pyproject.toml").is_file());
    }
}
