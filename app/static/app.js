// Loading messages, adding rows and printing. Everything else works without this file.
document.querySelectorAll("form[data-busy]").forEach((form) => {
  form.addEventListener("submit", () => {
    const box = document.createElement("div");
    box.className = "busy";
    box.setAttribute("role", "status");
    box.textContent = form.dataset.busy;
    // After the form data is collected, so the pressed button's value is still sent.
    setTimeout(() => {
      form.querySelectorAll("button").forEach((b) => (b.disabled = true));
      document.body.append(box);
    });
  });
});

// Coming back with the browser's back button must not show a stuck page.
window.addEventListener("pageshow", (event) => {
  if (event.persisted) location.reload();
});

const add = document.querySelector("[data-add-row]");
if (add) {
  add.hidden = false;
  add.addEventListener("click", () => {
    const rows = document.querySelectorAll("tr.new");
    const last = rows[rows.length - 1];
    const row = last.cloneNode(true);
    row.querySelectorAll("[name]").forEach((field) => {
      field.name = field.name.replace(/\d+$/, (n) => Number(n) + 1);
      field.value = "";
    });
    last.after(row);
    row.querySelector("input").focus();
  });
}

const print = document.querySelector("[data-print]");
if (print) {
  print.hidden = false;
  print.addEventListener("click", () => window.print());
}

// The browser words its own file button in its own language, so the page shows one instead.
document.querySelectorAll(".file input").forEach((input) => {
  input.addEventListener("change", () => {
    if (input.files[0]) input.parentElement.querySelector("[data-file]").textContent = input.files[0].name;
  });
});
