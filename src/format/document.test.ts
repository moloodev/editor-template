import assert from "node:assert/strict";
import { test } from "vitest";
import { createDoc, createUndo, rootMap, writeJson } from "@moloodev/editor-sdk/crdt";
import startDocument from "../../assets/untitled.json";
import { readMessage, writeMessage } from "./document";

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);

test("edits the start document in place, preserves other fields, and supports undo", () => {
  const doc = createDoc();
  try {
    writeJson(doc, { ...startDocument, extra: "preserved" });
    const undo = createUndo(doc);
    writeMessage(doc, "Hello!");
    assert.equal(readMessage(doc), "Hello!");
    assert.equal(rootMap(doc).get("extra"), "preserved");
    assert.equal(rootMap(doc).get("$schema"), "https://example.moloo.sh/schemas/example/v1.json");
    undo.undo();
    assert.equal(readMessage(doc), "");
    rootMap(doc).set("message", 42);
    assert.throws(() => readMessage(doc), /message string/);
    assert.throws(() => writeMessage(doc, "overwrite"), /message string/);
  } finally {
    doc.destroy();
  }
});

test("preserves the root schema through editing and a JSON save round trip", () => {
  const doc = createDoc();
  const reopened = createDoc();
  try {
    writeJson(doc, startDocument);
    writeMessage(doc, "Saved message");
    const saved: unknown = JSON.parse(JSON.stringify(rootMap(doc).toJSON()));
    assert.ok(isRecord(saved));
    writeJson(reopened, saved);
    assert.equal(readMessage(reopened), "Saved message");
    assert.equal(rootMap(reopened).get("$schema"), "https://example.moloo.sh/schemas/example/v1.json");
  } finally {
    doc.destroy();
    reopened.destroy();
  }
});
