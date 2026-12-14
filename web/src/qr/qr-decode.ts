import jsQR from "jsqr";

export function decodeQr(image: ImageData): string | null {
  const result = jsQR(image.data, image.width, image.height, {
    inversionAttempts: "dontInvert",
  });
  return result ? result.data : null;
}
