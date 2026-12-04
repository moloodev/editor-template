import { defineEditorManifest } from "@moloodev/editor-sdk/view";

// Scaffold tokens: example.editor, /editor/example, .example.json, and the schema URI.
export default defineEditorManifest({
  id: "example.editor",
  title: "Example editor",
  description: "A minimal collaborative JSON editor",
  path: "/editor/example",
  icon: "tabler:file-text",
  fileTypes: [{
    extensions: [".example.json"],
    mimeTypes: ["application/json"],
    schema: "https://example.com/schemas/example/v1.json",
    storageMode: "json",
    label: "Example",
    icon: "tabler:file-text",
    color: "#5b6abf",
  }],
  assets: {
    dir: "./assets",
    start: [{
      path: "untitled.example.json",
      label: "Blank document",
      description: "Start with an empty message",
      blank: true,
    }],
  },
  layoutVersion: 1,
});
