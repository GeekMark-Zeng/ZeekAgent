import { Localized, useTranslation } from "../../../../../packages/design-system/i18n";
import { records, text, type RecordValue } from "../../../../../packages/client-core/records";
import { Button } from "../../../../../packages/design-system/ui";

const fieldLabels: Record<string, string> = {
  context_window_tokens: "Context window tokens",
  context_window_kind: "Context capacity type",
  max_input_tokens: "Input capacity",
  max_output_tokens: "Model output ceiling",
  vision: "Vision",
  tool_calling: "Tool calling",
  structured_output: "Structured output",
  reasoning: "Reasoning",
  reasoning_effort_levels: "Supported effort levels",
  reasoning_effort_default: "Reasoning effort",
  image_media_types: "Supported image types",
  input_modalities: "Input modalities",
  output_modalities: "Output modalities",
};
const modalityLabels: Record<string, string> = {
  text: "Text",
  image: "Images",
  audio: "Audio",
  video: "Video",
  pdf: "PDF",
};

export function ModelMetadataReference({
  baseline,
  onReset,
  disabled,
}: {
  baseline: RecordValue;
  onReset: () => void;
  disabled: boolean;
}) {
  const sources = records(baseline.metadata_sources);
  const t = useTranslation();
  return (
    <Localized>
      <div className="model-metadata-reference">
        <div className="model-metadata-heading">
          <strong>Initial configuration</strong>
          <Button disabled={disabled} onClick={onReset}>
            Restore initial values
          </Button>
        </div>
        {!sources.length && (
          <p>
            This endpoint has no matching model metadata. Check the model ID or enter the missing limits.
          </p>
        )}
        {sources.map((source, index) => (
          <div className="model-metadata-source" key={index}>
            <strong>
              {source.kind === "official" ? "Provider documentation" :
                source.kind === "catalog" ? "Offline reference (models.dev)" :
                source.kind === "sdk" ? "SDK reference" : "Provider model API"}
            </strong>
            {source.kind === "sdk" && (
              <span data-no-i18n>
                {text(source.label)}
                {source.version ? ` · ${text(source.version)}` : ""}
              </span>
            )}
            <small>
              {(Array.isArray(source.fields) ? source.fields : [])
                .map((field) => t(fieldLabels[String(field)] || String(field)))
                .join(" · ")}
            </small>
          </div>
        ))}
        {sources.some((source) => source.kind === "sdk") && (
          <p>SDK reference data; not an official capability guarantee.</p>
        )}
        {(["input_modalities", "output_modalities"] as const).map(
          (key) =>
            Array.isArray(baseline[key]) && (
              <p key={key}>
                <strong>{t(fieldLabels[key])}</strong>
                {": "}
                {(baseline[key] as unknown[])
                  .map((item) =>
                    t(modalityLabels[String(item)] || String(item)),
                  )
                  .join(", ") || t("None")}
              </p>
            ),
        )}
      </div>
    </Localized>
  );
}
