// Fetches the answer by itself, and later the reply of the lead technician. Without this script, the button
// "Get the answer" and loading the page again do the same.
const place = document.getElementById("answer");
const SLOW = 4000; // after this time the page says why nothing has come yet
const LOOK_AGAIN = Number(document.documentElement.dataset.every ?? 5000);

const show = (part) => {
  place.innerHTML = part;
  place.querySelector(".result")?.focus({ preventScroll: true });
  waitForReply();
};

async function getAnswer() {
  const status = place.querySelector(".wait strong");
  place.querySelector(".wait form").hidden = true;
  place.setAttribute("aria-busy", "true");
  const slow = setTimeout(() => (status.textContent = "The assistant is slow at the moment. The pages below fit your question best."), SLOW);
  try {
    const response = await fetch(place.dataset.ask, { method: "POST", headers: { accept: "text/x-part" } });
    if (!response.ok || response.redirected) throw new Error(String(response.status));
    const part = await response.text();
    place.removeAttribute("data-ask");
    show(part);
  } catch {
    status.textContent = "The answer did not come through. The pages below fit your question.";
    place.querySelector(".wait form").hidden = false;
  } finally {
    clearTimeout(slow);
    place.setAttribute("aria-busy", "false");
  }
}

function waitForReply() {
  const address = place.querySelector(".result")?.dataset.reply;
  if (!address) return;
  const again = setInterval(async () => {
    if (document.hidden) return;
    try {
      const response = await fetch(address, { headers: { accept: "text/x-part" } });
      if (response.status === 204) return;
      clearInterval(again);
      if (response.ok && !response.redirected) show(await response.text());
    } catch {
      // No network for a moment. The next try comes soon.
    }
  }, LOOK_AGAIN);
}

if (place.dataset.ask) getAnswer();
else waitForReply();
