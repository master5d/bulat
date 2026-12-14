import { useEffect, useRef } from "react";
import { decodeQr } from "./qr-decode";
import { t } from "../i18n/t";

export interface QrScannerProps {
  onResult: (text: string) => void;
  onError: (code: "camera_unavailable" | "camera_denied") => void;
  className?: string;
}

export function QrScanner({ onResult, onError, className }: QrScannerProps) {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const onResultRef = useRef(onResult);
  onResultRef.current = onResult;
  const onErrorRef = useRef(onError);
  onErrorRef.current = onError;

  useEffect(() => {
    let activeStream: MediaStream | null = null;
    let pollInterval: ReturnType<typeof setInterval> | null = null;
    let hasFired = false;
    let isCancelled = false;

    function stopTracks() {
      if (pollInterval !== null) {
        clearInterval(pollInterval);
        pollInterval = null;
      }
      if (activeStream) {
        for (const track of activeStream.getTracks()) {
          track.stop();
        }
        activeStream = null;
      }
      if (videoRef.current) {
        videoRef.current.srcObject = null;
      }
    }

    if (
      typeof navigator === "undefined" ||
      !navigator.mediaDevices ||
      typeof navigator.mediaDevices.getUserMedia !== "function"
    ) {
      onErrorRef.current("camera_unavailable");
      return;
    }

    let canvas: HTMLCanvasElement | null = null;

    navigator.mediaDevices
      .getUserMedia({ video: { facingMode: "environment" } })
      .then((stream) => {
        if (isCancelled) {
          for (const track of stream.getTracks()) {
            track.stop();
          }
          return;
        }

        activeStream = stream;
        const video = videoRef.current;
        if (video) {
          video.srcObject = stream;
          video.play().catch(() => {
            // Autoplay could be blocked; ignored
          });
        }

        canvas = document.createElement("canvas");

        pollInterval = setInterval(() => {
          if (hasFired || isCancelled) return;
          const currentVideo = videoRef.current;
          if (!currentVideo || currentVideo.videoWidth <= 0 || currentVideo.videoHeight <= 0) {
            return;
          }

          if (!canvas) {
            canvas = document.createElement("canvas");
          }
          canvas.width = currentVideo.videoWidth;
          canvas.height = currentVideo.videoHeight;
          const ctx = canvas.getContext("2d");
          if (!ctx) return;

          try {
            ctx.drawImage(currentVideo, 0, 0, canvas.width, canvas.height);
            const imageData = ctx.getImageData(0, 0, canvas.width, canvas.height);
            const text = decodeQr(imageData);
            if (text && !hasFired) {
              hasFired = true;
              stopTracks();
              onResultRef.current(text);
            }
          } catch {
            // Frame capture failed (e.g. canvas security or unready frame); ignore frame
          }
        }, 250);
      })
      .catch((err: unknown) => {
        if (isCancelled) return;
        const name = (err as { name?: string })?.name;
        if (name === "NotAllowedError" || name === "PermissionDeniedError") {
          onErrorRef.current("camera_denied");
        } else {
          onErrorRef.current("camera_unavailable");
        }
      });

    return () => {
      isCancelled = true;
      stopTracks();
    };
  }, []);

  return (
    <video
      ref={videoRef}
      playsInline
      muted
      autoPlay
      aria-label={t("qr.scanner_label")}
      className={className}
    />
  );
}
