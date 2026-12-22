import { highlightAll } from "microlighter"

for (const tabGroup of document.querySelectorAll(".tabs")) {
  tabGroup.addEventListener("click", () => highlightAll())
}

await highlightAll()
