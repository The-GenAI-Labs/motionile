import { Avatar, AvatarFallback, AvatarImage } from "@/components/ui/avatar";
import { isHttpsUrl } from "@/features/publishing/schemas/publishing.schema";

interface ConnectedAvatarProps {
  name: string;
  url: string | null | undefined;
  size?: "default" | "lg";
}

const initialsOf = (name: string): string => {
  const letters = name
    .split(/\s+/)
    .filter((part) => part !== "")
    .slice(0, 2)
    .map((part) => part.slice(0, 1).toUpperCase());
  return letters.join("") || "?";
};

export function ConnectedAvatar({ name, url, size = "default" }: ConnectedAvatarProps) {
  return (
    <Avatar size={size} aria-hidden="true">
      {url !== null && url !== undefined && isHttpsUrl(url) ? (
        <AvatarImage src={url} alt="" referrerPolicy="no-referrer" />
      ) : null}
      <AvatarFallback>{initialsOf(name)}</AvatarFallback>
    </Avatar>
  );
}
