// What is on a page, to print it or to keep it in a file that opens on its own.
function copy(node) {
  const paper = document.createElement('article');
  paper.className = 'paper';
  paper.append(node.cloneNode(true));
  paper.querySelectorAll('.screen').forEach((x) => x.remove());
  paper.querySelectorAll('details').forEach((x) => (x.open = true));
  paper.querySelectorAll('a').forEach((x) => x.removeAttribute('href'));   // they only lead somewhere here
  return paper;
}

export function print(node) {
  const paper = copy(node);
  document.body.append(paper);
  addEventListener('afterprint', () => paper.remove(), { once: true });
  window.print();
}

export function save(node, name) {
  const rules = [...document.styleSheets].flatMap((sheet) => [...sheet.cssRules]).filter((r) => !(r instanceof CSSFontFaceRule)).map((r) => r.cssText).join('\n');
  const page = document.implementation.createHTMLDocument(name);
  page.documentElement.lang = document.documentElement.lang;
  const charset = page.createElement('meta'), size = page.createElement('meta');
  charset.setAttribute('charset', 'utf-8');
  Object.assign(size, { name: 'viewport', content: 'width=device-width,initial-scale=1' });
  page.head.prepend(charset, size);
  page.body.append(page.importNode(copy(node), true));
  const link = Object.assign(document.createElement('a'), {
    href: URL.createObjectURL(new Blob(['<!doctype html>\n' + page.documentElement.outerHTML.replace('</head>', () => `<style>${rules.replaceAll('</', '<\\/')}</style></head>`)], { type: 'text/html' })), download: name + '.html' });
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 10000);
}
