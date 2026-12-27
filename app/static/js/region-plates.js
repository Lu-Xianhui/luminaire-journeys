(() => {
  const figure = document.querySelector(".map-region-art[data-area]");
  if (!figure) return;
  const plates = JSON.parse(document.getElementById("journey-plates").textContent);
  const main = figure.querySelector(".place-plate");
  const label = figure.querySelector(".plate-name");
  const fallback = figure.querySelector(".engraved-art");
  const boundary = figure.querySelector(".plate-postmark span");
  let current = 0;
  let sequence = 0;

  function showOriginal() {
    main.hidden = true;
    fallback.hidden = false;
  }

  function setScene(selector, image, url) {
    const crop = figure.querySelector(selector);
    crop.style.setProperty("--ratio", image.aspect);
    const source = crop.querySelector("img");
    for (const property of ["width", "height", "left", "top"]) {
      source.style[property] = image[property] + "%";
    }
    source.src = url;
  }

  async function turn(direction) {
    const ticket = ++sequence;
    current = (current + direction + plates.length) % plates.length;
    const plate = plates[current];
    const urls = [plate.art, plate.landscape].map(image => figure.dataset.static + image.file);
    try {
      await Promise.all(urls.map(url => {
        const preload = new Image();
        preload.src = url;
        return preload.decode();
      }));
      if (ticket !== sequence) return;
      setScene(".plate-scene", plate.art, urls[0]);
      setScene(".plate-inset", plate.landscape, urls[1]);
      boundary.style.clipPath = "polygon(" + plate.outline + ")";
      main.setAttribute("aria-label", plate.label + "，" + plate.art.alt);
      main.hidden = false;
      fallback.hidden = true;
      figure.classList.add("is-switching");
    } catch {
      if (ticket !== sequence) return;
      showOriginal();
    }
    figure.dataset.area = plate.code;
    label.textContent = plate.label;
    label.title = plate.label;
  }

  label.title = label.textContent;
  main.addEventListener("animationend", () => figure.classList.remove("is-switching"));
  for (const source of main.querySelectorAll("img")) {
    source.addEventListener("error", showOriginal);
    if (source.complete && !source.naturalWidth) showOriginal();
  }
  for (const button of figure.querySelectorAll("[data-turn]")) {
    button.addEventListener("click", () => turn(Number(button.dataset.turn)));
  }
})();
