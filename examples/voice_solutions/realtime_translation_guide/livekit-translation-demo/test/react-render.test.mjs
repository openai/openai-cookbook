import assert from "node:assert/strict"
import test from "node:test"
import { createElement } from "react"
import { renderToStaticMarkup } from "react-dom/server"

test("the installed React and React DOM can render together", () => {
  const element = createElement("span", null, "Translation")
  assert.equal(renderToStaticMarkup(element), "<span>Translation</span>")
})
