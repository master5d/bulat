import { useEffect, useState } from "react";

import { shopDay } from "./shop-day";

type ShopDayState = {
  timezone: string | null;
  day: string;
};

export function useShopDay(timezone: string | null): string {
  const [state, setState] = useState<ShopDayState>(() => ({
    timezone,
    day: timezone ? shopDay(timezone, Date.now()) : "",
  }));

  if (state.timezone !== timezone) {
    setState({
      timezone,
      day: timezone ? shopDay(timezone, Date.now()) : "",
    });
  }

  useEffect(() => {
    const update = () => {
      const next = timezone ? shopDay(timezone, Date.now()) : "";
      setState((current) => current.day === next ? current : { timezone, day: next });
    };

    update();
    const intervalId = setInterval(update, 60_000);
    const handleVisibility = () => {
      if (document.visibilityState === "visible") update();
    };
    document.addEventListener("visibilitychange", handleVisibility);

    return () => {
      clearInterval(intervalId);
      document.removeEventListener("visibilitychange", handleVisibility);
    };
  }, [timezone]);

  return state.day;
}
