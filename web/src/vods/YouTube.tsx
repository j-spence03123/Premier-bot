import { useCallback, useEffect, useRef, useState, type RefObject } from "react";

const PLAYER_ORIGIN = "https://www.youtube-nocookie.com";

export interface Player {
  frame: RefObject<HTMLIFrameElement | null>;
  /** Where the video is, in seconds, once the player has reported it. */
  time: number | null;
  /** Whether the player answers commands; if not, timestamps open the video on YouTube instead. */
  ready: boolean;
  seek: (seconds: number) => void;
  connect: () => void;
}

/** Controls an embedded YouTube player through its postMessage protocol, without loading YouTube's own script
 *  (the site's Content-Security-Policy only runs its own). */
export function usePlayer(): Player {
  const frame = useRef<HTMLIFrameElement | null>(null);
  const [time, setTime] = useState<number | null>(null);
  const [ready, setReady] = useState(false);
  const retry = useRef<number | null>(null);

  const post = useCallback((message: object) => {
    frame.current?.contentWindow?.postMessage(JSON.stringify(message), PLAYER_ORIGIN);
  }, []);

  useEffect(() => {
    const listen = (event: MessageEvent) => {
      if (event.origin !== PLAYER_ORIGIN || event.source !== frame.current?.contentWindow) return;
      let data: { event?: string; info?: { currentTime?: unknown } | null } | null = null;
      try {
        data = typeof event.data === "string" ? JSON.parse(event.data) : event.data;
      } catch {
        return;
      }
      if (!data) return;
      setReady(true);
      if (retry.current !== null) {
        window.clearInterval(retry.current);
        retry.current = null;
      }
      const current = data.info?.currentTime;
      if (typeof current === "number" && Number.isFinite(current)) setTime(current);
    };
    window.addEventListener("message", listen);
    return () => {
      window.removeEventListener("message", listen);
      if (retry.current !== null) window.clearInterval(retry.current);
    };
  }, []);

  // The player only starts reporting after it hears "listening"; it may not be ready the moment the frame loads.
  const connect = useCallback(() => {
    let tries = 0;
    if (retry.current !== null) window.clearInterval(retry.current);
    const hello = () => {
      post({ event: "listening", id: 1, channel: "widget" });
      if (++tries >= 20 && retry.current !== null) {
        window.clearInterval(retry.current);
        retry.current = null;
      }
    };
    hello();
    retry.current = window.setInterval(hello, 500);
  }, [post]);

  const seek = useCallback(
    (seconds: number) => {
      post({ event: "command", func: "seekTo", args: [seconds, true] });
      post({ event: "command", func: "playVideo", args: [] });
      setTime(seconds);
      frame.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
    },
    [post],
  );

  return { frame, time, ready, seek, connect };
}

export function YouTubeFrame({ videoId, title, player }: { videoId: string; title: string; player: Player }) {
  const origin = encodeURIComponent(window.location.origin);
  return (
    <div className="vod-frame">
      <iframe
        ref={player.frame}
        src={`${PLAYER_ORIGIN}/embed/${videoId}?enablejsapi=1&rel=0&playsinline=1&origin=${origin}`}
        title={title}
        onLoad={player.connect}
        allow="autoplay; encrypted-media; picture-in-picture; fullscreen"
        allowFullScreen
        // YouTube refuses to play embeds that send no referrer; the site's own policy sends none to other sites.
        referrerPolicy="strict-origin-when-cross-origin"
      />
    </div>
  );
}
