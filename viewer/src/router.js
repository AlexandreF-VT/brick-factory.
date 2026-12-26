// Navigation entre les pages : #accueil, #projets, #parcours/mon-idée…
// Une page est un objet { id, label, mount(root), show(argument), hide() }.
//   label : son nom dans la barre, ou null si on n'y arrive que par un lien ;
//   parent : page à marquer dans la barre à sa place, quand elle n'y est pas ;
//   keepsPlace : revenir où on en était dans la liste ;
//   mount : appelé une fois, avec l'élément vide de la page ;
//   show, hide : appelés à chaque arrivée et départ (facultatifs).

import { el } from "./dom.js";

const pages = new Map();
let shown = null;

export function start(list, nav, main) {
  for (const page of list) {
    const root = document.getElementById(`page-${page.id}`) ?? el("section", { id: `page-${page.id}` });
    root.classList.add("page");
    root.hidden = true;
    main.append(root);
    const link = page.label && el("a", { href: `#${page.id}` }, page.label);
    if (link) nav.append(link);
    pages.set(page.id, { page, root, link, mounted: false });
  }
  window.addEventListener("hashchange", follow);
}

const target = () => {
  const [id, ...rest] = decodeURIComponent(location.hash.slice(1)).split("/");
  return pages.has(id) ? [id, rest.join("/")] : [pages.keys().next().value, ""];
};

export function follow() {
  const [id, argument] = target();
  const next = pages.get(id);
  const linkOf = ({ page, link }) => link ?? pages.get(page.parent)?.link;
  if (shown !== next) {
    if (shown) {
      shown.scroll = shown.page.keepsPlace ? shown.root.scrollTop : 0;
      shown.root.hidden = true;
      linkOf(shown)?.removeAttribute("aria-current");
      shown.page.hide?.();
    }
    shown = next;
    next.root.hidden = false;
    linkOf(next)?.setAttribute("aria-current", "page");
    if (!next.mounted) {
      next.mounted = true;
      next.page.mount?.(next.root);
    }
    next.root.scrollTop = next.scroll ?? 0;
  }
  next.page.show?.(argument);
}

export function go(id, argument = "") {
  const hash = `#${id}${argument && `/${encodeURIComponent(argument)}`}`;
  if (location.hash === hash) follow();
  else location.hash = hash;
}

export const isShown = (id) => shown?.page.id === id;
