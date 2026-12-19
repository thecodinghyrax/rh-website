// Devotional form: direct-to-Azure MP3 upload, title placeholder, tag suggestions.
(function () {
  "use strict";
  var form = document.getElementById("devotional-form");
  if (!form) return;
  document.querySelectorAll(".js-only").forEach(function (el) { el.classList.add("js-ready"); });

  var csrf = form.querySelector("input[name=csrf_token]").value;
  var dateInput = form.querySelector("#date");
  var titleInput = form.querySelector("#title");
  var audioUrl = form.querySelector("#audio_url");
  var audioBytes = form.querySelector("#audio_bytes");
  var preview = document.getElementById("audio-preview");
  var saveButton = document.getElementById("save-button");

  function postJSON(url, body) {
    return fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrf },
      body: JSON.stringify(body),
      credentials: "same-origin",
    }).then(function (response) {
      return response.json().catch(function () { return {}; }).then(function (data) {
        if (!response.ok) throw new Error(data.error || "Something went wrong (" + response.status + ").");
        return data;
      });
    });
  }

  // "Devotionals for 12-21-2026" as the title placeholder, following the date.
  function updateTitlePlaceholder() {
    var parts = (dateInput.value || "").split("-");
    if (parts.length === 3) titleInput.placeholder = "Devotionals for " + parts[1] + "-" + parts[2] + "-" + parts[0];
  }
  dateInput.addEventListener("change", updateTitlePlaceholder);
  updateTitlePlaceholder();

  audioUrl.addEventListener("change", function () {
    audioBytes.value = "";  // size unknown for a pasted link
    if (audioUrl.value) { preview.src = audioUrl.value; preview.hidden = false; }
  });

  // --- Upload ---------------------------------------------------------------
  var fileInput = document.getElementById("audio-file");
  var statusEl = document.getElementById("upload-status");
  var progress = document.getElementById("upload-progress");
  var maxBytes = Number(form.dataset.maxMb) * 1024 * 1024;

  function setStatus(text, isError) {
    statusEl.textContent = text;
    statusEl.classList.toggle("error", !!isError);
  }

  function putToAzure(url, file) {
    return new Promise(function (resolve, reject) {
      var xhr = new XMLHttpRequest();
      xhr.open("PUT", url);
      xhr.setRequestHeader("x-ms-blob-type", "BlockBlob");
      xhr.setRequestHeader("x-ms-blob-content-type", "audio/mpeg");
      xhr.setRequestHeader("Content-Type", "audio/mpeg");
      xhr.upload.addEventListener("progress", function (e) {
        if (e.lengthComputable) {
          progress.value = Math.round((e.loaded / e.total) * 100);
          setStatus("Uploading… " + progress.value + "%");
        }
      });
      xhr.addEventListener("load", function () {
        if (xhr.status >= 200 && xhr.status < 300) resolve();
        else reject(new Error("Azure refused the upload (" + xhr.status + ")."));
      });
      xhr.addEventListener("error", function () {
        reject(new Error("The upload couldn't reach Azure. If this keeps happening, the storage account's CORS settings may need updating."));
      });
      xhr.send(file);
    });
  }

  if (fileInput) {
    fileInput.addEventListener("change", function () {
      var file = fileInput.files[0];
      if (!file) return;
      if (!/\.mp3$/i.test(file.name) && file.type !== "audio/mpeg") {
        setStatus("Please choose an MP3 file.", true);
        return;
      }
      if (file.size > maxBytes) {
        setStatus("That file is over " + form.dataset.maxMb + " MB.", true);
        return;
      }
      if (!dateInput.value) {
        setStatus("Pick the devotional's date first.", true);
        return;
      }
      saveButton.disabled = true;
      progress.hidden = false;
      progress.value = 0;
      setStatus("Preparing upload…");
      postJSON(form.dataset.uploadEndpoint, { date: dateInput.value, size: file.size })
        .then(function (target) {
          return putToAzure(target.upload_url, file).then(function () { return target; });
        })
        .then(function (target) {
          audioUrl.value = target.public_url;
          audioBytes.value = String(file.size);
          preview.src = target.public_url;
          preview.hidden = false;
          setStatus("Uploaded " + file.name + " (" + (file.size / 1048576).toFixed(1) + " MB). Don't forget to save.");
        })
        .catch(function (err) { setStatus(err.message, true); })
        .finally(function () {
          saveButton.disabled = false;
          progress.hidden = true;
          fileInput.value = "";
        });
    });
  }

  // --- Tag suggestions ------------------------------------------------------
  var tagsInput = form.querySelector("#tags");
  var suggestButton = document.getElementById("suggest-tags");
  var chips = document.getElementById("tag-suggestions");

  function currentTags() {
    return tagsInput.value.split(",").map(function (t) { return t.trim(); }).filter(Boolean);
  }

  suggestButton.addEventListener("click", function () {
    chips.textContent = "Thinking…";
    postJSON(form.dataset.suggestEndpoint, {
      title: titleInput.value,
      description: form.querySelector("#description").value,
    }).then(function (data) {
      var have = currentTags().map(function (t) { return t.toLowerCase(); });
      var fresh = data.tags.filter(function (t) { return have.indexOf(t.toLowerCase()) === -1; });
      chips.textContent = fresh.length ? "" : "No new suggestions.";
      fresh.forEach(function (tag) {
        var chip = document.createElement("button");
        chip.type = "button";
        chip.className = "chip";
        chip.textContent = "+ " + tag;
        chip.addEventListener("click", function () {
          tagsInput.value = currentTags().concat([tag]).join(", ");
          chip.remove();
        });
        chips.appendChild(chip);
      });
    }).catch(function (err) { chips.textContent = err.message; });
  });
})();
