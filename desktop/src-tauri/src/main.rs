//! App Mac de Brick Factory : une fenêtre autour de la visionneuse.
//!
//! La page est celle du navigateur, servie par le moteur Python (127.0.0.1). Elle n'a accès à
//! aucune fonction de l'app : pas de « capability », pas de commande. Claude la commande comme
//! avant, et valider une impression y demande le même code.

#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod engine;

use std::path::Path;
use std::process::Command;
use std::sync::Mutex;
use std::thread;
use std::time::Duration;

use tauri::menu::{Menu, MenuBuilder, SubmenuBuilder};
use tauri::webview::NewWindowResponse;
use tauri::{AppHandle, Manager, Url, WebviewUrl, WebviewWindow, WebviewWindowBuilder};
use tauri_plugin_dialog::{DialogExt, MessageDialogKind};

use engine::Engine;

const TITLE: &str = "Brick Factory";
const WATCH: Duration = Duration::from_secs(5);

/// Moteur en service, une fois démarré.
#[derive(Default)]
struct Current(Mutex<Option<Engine>>);

impl Current {
    fn get(&self) -> Option<Engine> {
        self.0.lock().ok()?.clone()
    }

    fn set(&self, engine: Option<Engine>) {
        if let Ok(mut current) = self.0.lock() {
            *current = engine;
        }
    }
}

fn main() {
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .manage(Current::default())
        .menu(menu)
        .on_menu_event(|app, event| on_menu(app, event.id().as_ref()))
        .setup(|app| {
            let window = open_window(app.handle())?;
            let handle = app.handle().clone();
            thread::spawn(move || watch(&handle, &window));
            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("l'app ne démarre pas");
}

fn open_window(app: &AppHandle) -> tauri::Result<WebviewWindow> {
    let handle = app.clone();
    WebviewWindowBuilder::new(app, "main", WebviewUrl::App("index.html".into()))
        .title(TITLE)
        .inner_size(1280.0, 820.0)
        .min_inner_size(760.0, 520.0)
        .on_navigation(move |url| {
            let engine = handle.state::<Current>().get();
            let inside = stays_inside(url, engine.as_ref().map(|e| &e.url));
            if !inside {
                open_link(url);
            }
            inside
        })
        .on_new_window(|url, _| {
            open_link(&url); // le PDF de la notice et le site LEGO s'ouvrent dans le navigateur
            NewWindowResponse::Deny
        })
        .build()
}

/// La fenêtre ne montre que la page d'attente et le moteur.
fn stays_inside(url: &Url, engine: Option<&Url>) -> bool {
    url.scheme() == "tauri" || engine.is_some_and(|engine| url.origin() == engine.origin())
}

fn open_link(url: &Url) {
    if matches!(url.scheme(), "http" | "https") {
        open(url.as_str());
    }
}

fn open_folder(path: &Path) {
    let _ = std::fs::create_dir_all(path);
    open(&path.to_string_lossy());
}

fn open(target: &str) {
    let program = if cfg!(target_os = "macos") {
        "/usr/bin/open"
    } else {
        "xdg-open"
    };
    let _ = Command::new(program).arg(target).status();
}

/// Relance le moteur s'il s'arrête ; recharge la page quand il a été mis à jour.
fn watch(app: &AppHandle, window: &WebviewWindow) {
    let Ok(waiting) = window.url() else { return };
    let current = app.state::<Current>();
    let (mut problem, mut saved) = (String::new(), false);
    loop {
        let known = current.get();
        let version = known.as_ref().and_then(|e| engine::version(&e.url));
        match (known, version) {
            (Some(engine), Some(version)) if version == engine.version => {}
            _ => match engine::start() {
                Ok(engine) => {
                    problem.clear();
                    let url = engine.url.clone();
                    current.set(Some(engine));
                    let _ = window.navigate(url);
                }
                Err(reason) => {
                    if reason != problem {
                        current.set(None);
                        let mut page = waiting.clone();
                        page.query_pairs_mut()
                            .clear()
                            .append_pair("erreur", &reason);
                        let _ = window.navigate(page);
                        problem = reason;
                    }
                }
            },
        }
        if !saved && problem.is_empty() {
            saved = true;
            thread::spawn(|| engine::bf(&["backup", "create", "--if-due"]));
        }
        thread::sleep(WATCH);
    }
}

fn menu(app: &AppHandle) -> tauri::Result<Menu<tauri::Wry>> {
    let main = SubmenuBuilder::new(app, TITLE)
        .about_with_text(format!("À propos de {TITLE}"), None)
        .separator()
        .hide_with_text(format!("Masquer {TITLE}"))
        .hide_others_with_text("Masquer les autres")
        .show_all_with_text("Tout afficher")
        .separator()
        .quit_with_text(format!("Quitter {TITLE}"))
        .build()?;
    // Sans menu Édition, macOS ne transmet pas Cmd+C et Cmd+V à la page.
    let edit = SubmenuBuilder::new(app, "Édition")
        .undo_with_text("Annuler")
        .redo_with_text("Rétablir")
        .separator()
        .cut_with_text("Couper")
        .copy_with_text("Copier")
        .paste_with_text("Coller")
        .select_all_with_text("Tout sélectionner")
        .build()?;
    let workshop = SubmenuBuilder::new(app, "Atelier")
        .text("save", "Sauvegarder les projets")
        .text("backups", "Ouvrir le dossier des sauvegardes")
        .separator()
        .text("projects", "Ouvrir le dossier des projets")
        .text("browser", "Ouvrir dans le navigateur")
        .build()?;
    let window = SubmenuBuilder::new(app, "Fenêtre")
        .minimize_with_text("Réduire")
        .fullscreen_with_text("Plein écran")
        .close_window_with_text("Fermer")
        .build()?;
    MenuBuilder::new(app)
        .items(&[&main, &edit, &workshop, &window])
        .build()
}

fn on_menu(app: &AppHandle, id: &str) {
    if id == "save" {
        let app = app.clone();
        thread::spawn(move || save(&app));
        return;
    }
    let Some(engine) = app.state::<Current>().get() else {
        return;
    };
    match id {
        "backups" => open_folder(&engine.backup_dir),
        "projects" => open_folder(&engine.projects_dir),
        "browser" => open_link(&engine.url),
        _ => {}
    }
}

fn save(app: &AppHandle) {
    let (title, text, kind) = match engine::bf(&["backup", "create"]) {
        Ok(text) => ("Projets sauvegardés", text, MessageDialogKind::Info),
        Err(text) => ("Sauvegarde impossible", text, MessageDialogKind::Error),
    };
    app.dialog()
        .message(text)
        .title(title)
        .kind(kind)
        .show(|_| {});
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_the_engine_opens_in_the_window() {
        let url = |text: &str| Url::parse(text).unwrap();
        let engine = url("http://127.0.0.1:8765");
        let inside = |text: &str| stays_inside(&url(text), Some(&engine));
        assert!(inside("tauri://localhost/index.html?erreur=x"));
        assert!(inside("http://127.0.0.1:8765/api/health"));
        assert!(!inside("http://127.0.0.1:8766/"));
        assert!(!inside("http://127.0.0.1.exemple.fr:8765/"));
        assert!(!inside("https://www.lego.com/"));
        assert!(!stays_inside(&engine, None));
    }
}
