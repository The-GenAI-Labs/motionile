const MS_PER_SECOND = 1_000;
const SECONDS_PER_MINUTE = 60;
const MINUTES_PER_HOUR = 60;

const pad = (value: number, length = 2): string => value.toString().padStart(length, "0");

export const formatTimecode = (ms: number, fps: number): string => {
  const safe = Math.max(0, Math.round(ms));
  const totalSeconds = Math.floor(safe / MS_PER_SECOND);
  const frames = Math.min(fps - 1, Math.floor(((safe % MS_PER_SECOND) / MS_PER_SECOND) * fps));
  const seconds = totalSeconds % SECONDS_PER_MINUTE;
  const totalMinutes = Math.floor(totalSeconds / SECONDS_PER_MINUTE);
  const minutes = totalMinutes % MINUTES_PER_HOUR;
  const hours = Math.floor(totalMinutes / MINUTES_PER_HOUR);
  return `${pad(hours)}:${pad(minutes)}:${pad(seconds)}:${pad(frames)}`;
};

export const formatDuration = (ms: number): string => {
  const totalSeconds = Math.max(0, Math.round(ms / MS_PER_SECOND));
  const minutes = Math.floor(totalSeconds / SECONDS_PER_MINUTE);
  const seconds = totalSeconds % SECONDS_PER_MINUTE;
  return `${minutes.toString()}:${pad(seconds)}`;
};

export const spokenDuration = (ms: number): string => {
  const totalSeconds = Math.max(0, Math.round(ms / MS_PER_SECOND));
  const minutes = Math.floor(totalSeconds / SECONDS_PER_MINUTE);
  const seconds = totalSeconds % SECONDS_PER_MINUTE;
  const secondsText = `${seconds.toString()} ${seconds === 1 ? "second" : "seconds"}`;
  if (minutes === 0) {
    return secondsText;
  }
  const minutesText = `${minutes.toString()} ${minutes === 1 ? "minute" : "minutes"}`;
  return seconds === 0 ? minutesText : `${minutesText} ${secondsText}`;
};

export const formatRulerLabel = (ms: number): string => {
  const totalSeconds = ms / MS_PER_SECOND;
  const minutes = Math.floor(totalSeconds / SECONDS_PER_MINUTE);
  const seconds = totalSeconds - minutes * SECONDS_PER_MINUTE;
  const secondsText = Number.isInteger(seconds)
    ? pad(seconds)
    : seconds.toFixed(1).padStart(4, "0");
  return `${minutes.toString()}:${secondsText}`;
};
