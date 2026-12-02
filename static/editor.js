const form = document.querySelector("#editor");
const draft = JSON.parse(document.querySelector("#draft").textContent);
const themes = JSON.parse(document.querySelector("#themes").textContent);
const field = name => form.elements.namedItem(name);
const rows = document.querySelector("#rows");
const preview = document.querySelector("#preview");
let logo = draft.logo;
let objectURL;
let dragRow;
field("theme").value = draft.theme;

function el(tag, text, cls) {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}
function ink(color) {
  const rgb = color.match(/\w\w/g).map(s => parseInt(s, 16) / 255)
    .map(v => v <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4);
  return rgb[0] * .2126 + rgb[1] * .7152 + rgb[2] * .0722 > .2 ? "#101119" : "#fff";
}
function sync() {
  const links = Array.from(rows.children, row => ({
    id: row.dataset.id, label: row.querySelector(".item-title").value,
    url: row.querySelector(".item-url").value, kind: row.querySelector("select").value
  }));
  field("links").value = JSON.stringify(links);
  preview.replaceChildren();
  preview.style.background = field("background").value;
  preview.style.color = ink(field("background").value);
  const name = field("name").value;
  const avatar = el(logo ? "img" : "span", logo ? "" : name.slice(0, 1), "avatar initial");
  if (logo) { avatar.src = logo; avatar.alt = ""; }
  preview.append(avatar, el("h2", name), el("p", field("bio").value));
  for (const item of links) {
    const node = el(item.kind === "heading" ? "h3" : "div", item.label || "Untitled", item.kind === "heading" ? "" : "profile-link");
    if (item.kind !== "heading") {
      node.style.background = field("accent").value;
      node.style.color = ink(field("accent").value);
      if (item.kind === "social") node.classList.add("social");
    }
    preview.append(node);
  }
}
function addItem(item = {kind:"link",label:"",url:"",id:""}) {
  const row = el("div", "", "item");
  row.dataset.id = item.id;
  const type = el("select");
  for (const [value,label] of [["link","Link button"],["social","Social link"],["heading","Section heading"]]) type.add(new Option(label,value));
  type.value = item.kind;
  const title = el("input", "", "item-title");
  title.maxLength = 100; title.required = true; title.value = item.label;
  const url = el("input", "", "item-url");
  url.type = "url"; url.placeholder = "https://"; url.value = item.url;
  for (const [text, input] of [["Item type",type],["Title",title],["Destination",url]]) {
    const label = el("label",text); label.append(input); row.append(label);
  }
  const detectType = () => {url.parentElement.hidden = type.value === "heading"; url.required = !url.parentElement.hidden;};
  type.onchange = detectType; detectType();
  const controls = el("div","","row-actions");
  for (const cmd of ["Move up","Move down","Remove"]) {
    const b = el("button",cmd,"plain"); b.type = "button";
    b.onclick = () => {
      if (cmd === "Remove") row.remove();
      if (cmd === "Move up" && row.previousElementSibling) row.previousElementSibling.before(row);
      if (cmd === "Move down" && row.nextElementSibling) row.nextElementSibling.after(row);
      sync();
    };
    controls.append(b);
  }
  const grip = el("span","Drag to reorder"); grip.draggable = true;
  grip.ondragstart = event => {dragRow = row; event.dataTransfer.setData("text/plain","item");};
  grip.ondragend = () => {dragRow = null;};
  row.ondragover = event => {if (dragRow) event.preventDefault();};
  row.ondrop = event => {event.preventDefault(); if (dragRow && dragRow !== row) row.before(dragRow); sync();};
  controls.prepend(grip); row.append(controls); rows.append(row);
  return title;
}
for (const item of draft.links) addItem(item);
document.querySelector("#add").onclick = () => {addItem().focus(); sync();};
field("theme").onchange = () => {
  [field("background").value, field("accent").value] = themes[field("theme").value];
  sync();
};
function refreshLogo() {
  if (objectURL) URL.revokeObjectURL(objectURL);
  objectURL = field("logo").files.length ? URL.createObjectURL(field("logo").files[0]) : "";
  logo = objectURL || (field("remove_logo")?.checked ? "" : draft.logo);
  sync();
}
field("logo").onchange = refreshLogo;
if (field("remove_logo")) field("remove_logo").onchange = refreshLogo;
form.addEventListener("input",sync);
form.addEventListener("submit",sync);
sync();
