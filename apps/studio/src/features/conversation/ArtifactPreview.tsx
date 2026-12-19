import { useEffect, useState } from "react";
import { request, downloadFile } from "../../../../../packages/desktop-bridge/channel-client";
import { useQuery } from "../../state/queries";
import { record, text } from "../../../../../packages/client-core/records";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { Button } from "../../../../../packages/design-system/ui";
import { useClient } from "../../state/client-context";
export function ArtifactPreview({
  id,
  image = false,
  expected,
  actualSize,
  inlineSession,
}: {
  id: string;
  image?: boolean;
  expected?: { sessionId: string; digest: string };
  actualSize?: boolean;
  inlineSession?: string;
}) {
  return id ? <ArtifactContent key={id} id={id} image={image} expected={expected} actualSize={actualSize}
    inlineSession={inlineSession} /> : null;
}

function ArtifactContent({ id, image, expected, actualSize, inlineSession }: {
  id: string; image: boolean; expected?: { sessionId: string; digest: string }; actualSize?: boolean;
  inlineSession?: string;
}) {
  const t = useTranslation();
  const metadata = useQuery("getArtifact", { path: { artifact_id: id } }, !!id);
  const [url, setUrl] = useState("");
  const [loadError, setLoadError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const { notice } = useClient();
  const recorded = !!expected;
  const origin = record(metadata.row.origin);
  const verified = !expected || (metadata.row.id === id && metadata.row.status === "ready" &&
    metadata.row.digest === expected.digest && origin.session_id === expected.sessionId && origin.purpose === "evidence");
  const type = text(metadata.row.media_type);
  const inlineAllowed = !inlineSession || (metadata.row.id === id && metadata.row.status === "ready" &&
    origin.session_id === inlineSession && /^(image\/(?:png|jpeg|gif|webp))$/.test(type));
  useEffect(() => {
    if (!verified || !inlineAllowed || !image || !type.startsWith("image/")) return;
    let disposed = false;
    let objectUrl = "";
    void request("getArtifactContent", { path: { artifact_id: id } })
      .then((response) => {
        if (disposed) return;
        if (!response.body_base64) {
          if (recorded) setLoadError("The recorded browser evidence is unavailable.");
          return;
        }
        const bytes = Uint8Array.from(atob(response.body_base64), (character) =>
          character.charCodeAt(0),
        );
        objectUrl = URL.createObjectURL(
          new Blob([bytes], { type }),
        );
        setUrl(objectUrl);
      })
      .catch((error) => {
        if (disposed) return;
        const message = error instanceof Error ? error.message : String(error);
        if (recorded) setLoadError(message);
        else if (!inlineSession) notice(message);
      });
    return () => {
      disposed = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [id, image, type, verified, attempt, recorded, inlineAllowed, inlineSession]);
  if (inlineSession) return url && inlineAllowed
    ? <img className="hyper-reply-image" src={url} alt={text(metadata.row.filename, t("Attached image"))} />
    : null;
  if (expected && !verified) {
    return metadata.error || metadata.loaded
      ? <p role="alert">{t(metadata.error?.message || "The recorded browser evidence is unavailable.")}</p>
      : <p role="status">{t("Loading…")}</p>;
  }
  if (recorded && loadError) return <div className="browser-panel-empty" role="alert">
    <p>{t(loadError)}</p>
    <Button onClick={() => { setLoadError(""); setAttempt(value => value + 1); }}>{t("Retry")}</Button>
  </div>;
  if (recorded && !url) return <p className="browser-panel-empty" role="status">{t("Loading…")}</p>;
  const picture = url && <img src={url} alt={text(metadata.row.filename, "Attached image")} />;
  return (
    <div className="message-artifact">
      {picture && actualSize !== undefined ? (
        <div className="browser-capture-frame" data-actual-size={actualSize} tabIndex={actualSize ? 0 : undefined}
          role="region" aria-label={t("Screenshot contents")}>
          {picture}
        </div>
      ) : picture}
      <Button
        icon="download"
        onClick={() =>
          void downloadFile(id, text(metadata.row.filename, "artifact")).catch(
            (error) => notice(error.message),
          )
        }
      >
        {text(metadata.row.filename) || id}
      </Button>
    </div>
  );
}
