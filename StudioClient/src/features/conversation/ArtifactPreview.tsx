import { useEffect, useState } from "react";
import { request, downloadFile } from "../../bridge/channel-client";
import { useQuery } from "../../state/queries";
import { text } from "../../state/records";
import { Button } from "../../ui";
import { useClient } from "../../state/client-context";
export function ArtifactPreview({
  id,
  image = false,
}: {
  id: string;
  image?: boolean;
}) {
  return id ? <ArtifactContent id={id} image={image} /> : null;
}

function ArtifactContent({ id, image }: { id: string; image: boolean }) {
  const metadata = useQuery("getArtifact", { path: { artifact_id: id } }, !!id);
  const [url, setUrl] = useState("");
  const { notice } = useClient();
  useEffect(() => {
    if (!image || !text(metadata.row.media_type).startsWith("image/")) return;
    let disposed = false;
    let objectUrl = "";
    void request("getArtifactContent", { path: { artifact_id: id } })
      .then((response) => {
        if (disposed || !response.body_base64) return;
        const bytes = Uint8Array.from(atob(response.body_base64), (character) =>
          character.charCodeAt(0),
        );
        objectUrl = URL.createObjectURL(
          new Blob([bytes], { type: text(metadata.row.media_type) }),
        );
        setUrl(objectUrl);
      })
      .catch((error) => notice(error.message));
    return () => {
      disposed = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [id, image, metadata.row.media_type]);
  return (
    <div className="message-artifact">
      {url && (
        <img src={url} alt={text(metadata.row.filename, "Attached image")} />
      )}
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
