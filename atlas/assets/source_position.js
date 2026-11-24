"use strict";

function highlightSourceColumn(code, firstByte, targetByte) {
  if (!Number.isSafeInteger(targetByte) || targetByte < firstByte || !firstByte) return false;
  const text = code.textContent;
  let byte = firstByte, offset = 0;
  for (const char of text) {
    if (byte === targetByte) {
      const mark = document.createElement("mark");
      mark.textContent = char;
      mark.title = "UTF-8 byte column " + targetByte;
      code.replaceChildren(text.slice(0, offset), mark, text.slice(offset + char.length));
      return true;
    }
    const cp = char.codePointAt(0);
    byte += cp <= 0x7f ? 1 : cp <= 0x7ff ? 2 : cp <= 0xffff ? 3 : 4;
    offset += char.length;
    if (byte > targetByte) break;
  }
  return false;
}
