import sharp from "sharp";

const SRC = "public/logo-full.jpg";
// Crop box around the shield mark (source is 1039x768). Tune as needed.
const left = Number(process.argv[2] ?? 365);
const top = Number(process.argv[3] ?? 175);
const side = Number(process.argv[4] ?? 335);

const meta = await sharp(SRC).metadata();
console.log("source:", meta.width, "x", meta.height);

const crop = { left, top, width: side, height: side };
console.log("crop:", crop);

await sharp(SRC).extract(crop).resize(512, 512).png().toFile("public/logo.png");
await sharp(SRC).extract(crop).resize(256, 256).png().toFile("app/icon.png");
await sharp(SRC).extract(crop).resize(180, 180).png().toFile("public/apple-icon.png");
console.log("wrote public/logo.png, app/icon.png, public/apple-icon.png");
