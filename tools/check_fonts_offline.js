// Verify that the page uses local brand font subsets instead of full font files.
const puppeteer = require("puppeteer-core");

async function main() {
  const browser = await puppeteer.launch({
    executablePath: "C:/Program Files/Google/Chrome/Application/chrome.exe",
    args: ["--no-sandbox", "--disable-dev-shm-usage"],
  });
  try {
    const page = await browser.newPage();
    const requests = new Set();
    page.on("request", request => {
      if (request.resourceType() === "font") requests.add(request.url());
    });
    const url = "http://localhost:3000/";
    await page.goto(url, { waitUntil: "networkidle2", timeout: 60000 });
    const loaded = await page.evaluate(async () => {
      const faces = await document.fonts.load('400 16px "Noto Sans SC"', "知穗");
      return faces.some(face => face.status === "loaded");
    });
    const pass = loaded && requests.size > 0 && [...requests].every(value => {
      const font = new URL(value);
      return font.origin === new URL(url).origin && font.pathname.startsWith("/fonts/ui/");
    });
    console.log(JSON.stringify({ pass, loaded, requests: [...requests] }, null, 2));
    process.exitCode = pass ? 0 : 1;
  } finally {
    await browser.close();
  }
}

main().catch(error => {
  console.error(error);
  process.exitCode = 2;
});
