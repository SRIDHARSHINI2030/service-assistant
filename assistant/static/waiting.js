// Keeps the number of waiting questions up to date for the lead technician.
const count = document.querySelector("[data-waiting]");
const more = document.getElementById("more");

setInterval(async () => {
  if (document.hidden) return;
  try {
    const response = await fetch("/waiting");
    if (!response.ok || response.redirected) return;
    const { waiting } = await response.json();
    count.textContent = waiting;
    count.hidden = !waiting;
    if (more) more.hidden = waiting <= Number(more.dataset.shown);
  } catch {
    // No network for a moment. The next try comes soon.
  }
}, 5000);
