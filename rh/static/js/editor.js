// Visual editor (Quill) for admin text. Each <div data-editor-for="field-id"> edits
// the hidden input with that id; the HTML is copied back into it when the form is submitted.
(function () {
  "use strict";
  document.querySelectorAll("[data-editor-for]").forEach(function (container) {
    var input = document.getElementById(container.dataset.editorFor);
    var quill = new Quill(container, {
      theme: "snow",
      modules: {
        toolbar: [
          [{ header: [2, 3, false] }],
          ["bold", "italic", "underline", "strike"],
          [{ list: "ordered" }, { list: "bullet" }, "blockquote"],
          ["link", "clean"],
        ],
      },
    });
    // The saved HTML was cleaned on the server, so loading it here is safe.
    quill.clipboard.dangerouslyPasteHTML(input.value || "");
    quill.history.clear();
    input.form.addEventListener("submit", function () {
      input.value = quill.getLength() > 1 ? quill.getSemanticHTML() : "";
    });
  });
})();
