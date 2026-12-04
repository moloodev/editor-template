import assert from "node:assert/strict";
import { test } from "vitest";
import { createDoc, createUndo, rootMap, writeJson } from "@moloodev/editor-sdk/crdt";
import startDocument from "../../assets/untitled.example.json";
import { readMessage, writeMessage } from "./document";

test("edits the start document in place, preserves other fields, and supports undo", () => {
  const doc = createDoc();
  try {
    writeJson(doc, { ...startDocument, extra: "preserved" });
    const undo = createUndo(doc);
    writeMessage(doc, "Hello!");
    assert.equal(readMessage(doc), "Hello!");
    assert.equal(rootMap(doc).get("extra"), "preserved");
    assert.equal(rootMap(doc).get("$schema"), "https://example.com/schemas/example/v1.json");
    undo.undo();
    assert.equal(readMessage(doc), "");
    rootMap(doc).set("message", 42);
    assert.throws(() => readMessage(doc), /message string/);
    assert.throws(() => writeMessage(doc, "overwrite"), /message string/);
  } finally {
    doc.destroy();
  }
});
