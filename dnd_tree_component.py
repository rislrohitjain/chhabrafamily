"""Streamlit CCv2 interactive drag-and-drop family tree component."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import streamlit as st

_HTML = """
<div class="dnd-wrapper">
  <div class="dnd-root-drop" id="root-drop">
    👑 Drop here to promote member to Root Ancestor (Gen 0)
  </div>
  <div id="tree-root"></div>
</div>
"""

_CSS = """
.dnd-wrapper {
  font-family: var(--st-font, system-ui, sans-serif);
  color: var(--st-text-color, #f0f6fc);
}
.dnd-root-drop {
  border: 1px dashed var(--st-border-color, #30363d);
  background: var(--st-secondary-background-color, #161b22);
  border-radius: 10px;
  padding: 10px 14px;
  margin-bottom: 12px;
  font-size: 0.86rem;
  font-weight: 600;
  transition: border-color 0.15s, background 0.15s;
}
.dnd-root-drop.drag-over {
  border-color: #f59e0b;
  background: rgba(245, 158, 11, 0.14);
}
.tree-branch {
  margin-left: 22px;
  padding-left: 14px;
  border-left: 1px dashed #334155;
}
.tree-root-branch {
  margin-left: 0;
  padding-left: 0;
  border-left: none;
}
.node-card {
  background: var(--st-secondary-background-color, #161b22);
  border: 1px solid var(--st-border-color, #30363d);
  border-radius: 10px;
  padding: 10px 13px;
  margin: 7px 0;
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  cursor: grab;
  transition: border-color 0.15s, background 0.15s;
}
.node-card:hover {
  border-color: #3b82f6;
}
.node-card.drag-over {
  border-color: #f59e0b;
  background: rgba(245, 158, 11, 0.14);
}
.badge {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 0.72rem;
  font-weight: 600;
  background: rgba(37, 99, 235, 0.22);
  color: #93c5fd;
  border: 1px solid rgba(59, 130, 246, 0.38);
}
.badge-gold {
  background: rgba(245, 158, 11, 0.16);
  color: #fcd34d;
  border-color: rgba(245, 158, 11, 0.4);
}
.badge-pink {
  background: rgba(236, 72, 153, 0.16);
  color: #f9a8d4;
  border-color: rgba(236, 72, 153, 0.38);
}
.meta {
  font-size: 0.78rem;
  opacity: 0.8;
  margin-top: 4px;
}
.actions {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}
.btn {
  border: 1px solid var(--st-border-color, #30363d);
  background: var(--st-background-color, #0e1117);
  color: var(--st-text-color, #f0f6fc);
  border-radius: 7px;
  padding: 4px 10px;
  font-size: 0.76rem;
  font-weight: 600;
  cursor: pointer;
}
.btn-primary {
  background: var(--st-primary-color, #2563eb);
  border-color: var(--st-primary-color, #2563eb);
  color: #fff;
}
.btn:hover {
  border-color: #60a5fa;
}
"""

_JS = """
export default function (component) {
  const { data, parentElement, setTriggerValue } = component;
  const rootEl = parentElement.querySelector("#tree-root");
  const rootDrop = parentElement.querySelector("#root-drop");
  if (!rootEl || !rootDrop) return;

  const members = (data && data.members) || [];
  const lang = (data && data.language) || "en";

  rootDrop.textContent = lang === "hi"
    ? "👑 किसी सदस्य को मूल पुरुष (Gen 0) बनाने के लिए यहाँ छोड़ें"
    : "👑 Drop here to promote member to Root Ancestor (Gen 0)";

  let draggedCode = null;

  rootDrop.ondragover = (e) => {
    e.preventDefault();
    rootDrop.classList.add("drag-over");
  };
  rootDrop.ondragleave = () => rootDrop.classList.remove("drag-over");
  rootDrop.ondrop = (e) => {
    e.preventDefault();
    rootDrop.classList.remove("drag-over");
    const code = draggedCode || e.dataTransfer.getData("text/plain");
    if (code) {
      setTriggerValue("move", { member_code: code, new_parent_code: null });
    }
  };

  if (!members.length) {
    rootEl.innerHTML = "<p style='opacity:0.7;'>No members found. Seed the tree first.</p>";
    return;
  }

  const byParent = {};
  for (const m of members) {
    const key = m.parent_code || "__ROOT__";
    if (!byParent[key]) byParent[key] = [];
    byParent[key].push(m);
  }

  function escapeHtml(str) {
    return String(str || "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");
  }

  function renderBranch(parentKey, isRoot) {
    const nodes = byParent[parentKey] || [];
    return nodes.map((m) => {
      const spouseTxt = m.spouse_name
        ? `<span class="badge badge-pink">💍 ${escapeHtml(m.spouse_name)}${m.spouse_father_name ? " (D/o " + escapeHtml(m.spouse_father_name) + ")" : ""}</span>`
        : "";
      return `
        <div class="${isRoot ? "tree-root-branch" : "tree-branch"}">
          <div class="node-card" draggable="true" data-code="${escapeHtml(m.member_code)}">
            <div>
              <div>
                <span class="badge">${escapeHtml(m.member_code)}</span>
                <strong style="margin:0 6px;">${escapeHtml(m.member_name)}</strong>
                <span class="badge badge-gold">Gen ${m.generation}</span>
                ${spouseTxt}
              </div>
              <div class="meta">
                ${escapeHtml(m.generation_title)} • ${escapeHtml(m.relationship || "Member")} • Father: ${escapeHtml(m.father_name)} • 📱 ${escapeHtml(m.mobile_number || "—")}
              </div>
            </div>
            <div class="actions">
              <button type="button" class="btn btn-primary act-child" data-code="${escapeHtml(m.member_code)}">+ Child</button>
              <button type="button" class="btn act-edit" data-code="${escapeHtml(m.member_code)}">Edit</button>
            </div>
          </div>
          ${renderBranch(m.member_code, false)}
        </div>
      `;
    }).join("");
  }

  rootEl.innerHTML = renderBranch("__ROOT__", true);

  rootEl.querySelectorAll(".node-card").forEach((card) => {
    const code = card.getAttribute("data-code");
    card.ondragstart = (e) => {
      draggedCode = code;
      e.dataTransfer.setData("text/plain", code);
    };
    card.ondragover = (e) => {
      e.preventDefault();
      card.classList.add("drag-over");
    };
    card.ondragleave = () => card.classList.remove("drag-over");
    card.ondrop = (e) => {
      e.preventDefault();
      card.classList.remove("drag-over");
      const src = draggedCode || e.dataTransfer.getData("text/plain");
      if (src && code && src !== code) {
        setTriggerValue("move", { member_code: src, new_parent_code: code });
      }
    };
  });

  rootEl.querySelectorAll(".act-child").forEach((btn) => {
    btn.onclick = (e) => {
      e.stopPropagation();
      setTriggerValue("select", { action: "add_child", member_code: btn.getAttribute("data-code") });
    };
  });

  rootEl.querySelectorAll(".act-edit").forEach((btn) => {
    btn.onclick = (e) => {
      e.stopPropagation();
      setTriggerValue("select", { action: "edit", member_code: btn.getAttribute("data-code") });
    };
  });
}
"""

_DND_TREE_COMPONENT = st.components.v2.component(
    "chhabra_dnd_tree",
    html=_HTML,
    css=_CSS,
    js=_JS,
)


def render_dnd_tree(
    members: list[dict[str, Any]],
    *,
    language: str = "en",
    key: str = "dnd_tree",
    on_move_change: Callable[[], None] | None = None,
    on_select_change: Callable[[], None] | None = None,
):
    """Mount the drag-and-drop family tree component and return its trigger state."""
    return _DND_TREE_COMPONENT(
        data={"members": members, "language": language},
        key=key,
        on_move_change=on_move_change or (lambda: None),
        on_select_change=on_select_change or (lambda: None),
    )
