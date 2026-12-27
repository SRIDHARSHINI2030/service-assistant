// Fetches the answer by itself. Without this script, the button "Get the answer" does the same.
const place = document.getElementById("answer");

if (place?.dataset.ask) {
  place.querySelector(".wait form").hidden = true;
  place.setAttribute("aria-busy", "true");
  fetch(place.dataset.ask, { method: "POST", headers: { accept: "text/x-part" } })
    .then(async (response) => {
      if (!response.ok || response.redirected) throw new Error(String(response.status));
      place.innerHTML = await response.text();
      place.removeAttribute("data-ask");
      place.querySelector("[tabindex='-1']")?.focus({ preventScroll: true });
    })
    .catch(() => {
      place.querySelector(".wait strong").textContent = "The answer did not come through. The pages below fit your question.";
      place.querySelector(".wait form").hidden = false;
    })
    .finally(() => place.setAttribute("aria-busy", "false"));
}
