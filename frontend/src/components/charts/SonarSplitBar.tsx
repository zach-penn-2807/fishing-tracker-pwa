import { formatCarpRatio, lbOzToGrams, type WeightUnit } from "../../utils/formatting";

export interface SonarSplitBarProps {
  readonly mirrorCount: number;
  readonly commonCount: number;
  readonly weightGramsList: readonly number[];
  readonly weightUnit: WeightUnit;
}

const TWENTY_LB_GRAMS = lbOzToGrams(20, 0); // 9072
const THIRTY_LB_GRAMS = lbOzToGrams(30, 0); // 13608

export function SonarSplitBar({
  mirrorCount,
  commonCount,
  weightGramsList,
  weightUnit,
}: SonarSplitBarProps) {
  const totalSpecies = mirrorCount + commonCount;
  const mirrorPct = totalSpecies > 0 ? Math.round((mirrorCount / totalSpecies) * 100) : 0;
  const commonPct = totalSpecies > 0 ? 100 - mirrorPct : 0;

  let smallCount = 0;
  let midCount = 0;
  let bigCount = 0;

  for (const g of weightGramsList) {
    if (!Number.isFinite(g) || g <= 0) continue;
    if (weightUnit === "kg") {
      if (g < 9000) smallCount += 1;
      else if (g < 13600) midCount += 1;
      else bigCount += 1;
    } else {
      if (g < TWENTY_LB_GRAMS) smallCount += 1;
      else if (g < THIRTY_LB_GRAMS) midCount += 1;
      else bigCount += 1;
    }
  }

  const smallLabel = weightUnit === "kg" ? "<9 kg" : "<20 lb";
  const midLabel = weightUnit === "kg" ? "9–13.5 kg" : "20–29 lb";
  const bigLabel = weightUnit === "kg" ? "13.6 kg+" : "30 lb+";

  return (
    <article
      data-testid="sonar-split-bar"
      className="rounded-lg bg-surface-container border border-outline-variant p-gutter-lg flex flex-col gap-gutter-md"
    >
      <header className="flex items-start justify-between gap-gutter-sm">
        <h3 className="font-headline text-title-md text-on-surface">Species &amp; Size Split</h3>
        <span className="font-mono text-mono-md text-secondary tabular-nums shrink-0">
          {mirrorCount} Mirror • {commonCount} Common
        </span>
      </header>

      <div
        className="w-full h-4 bg-surface-container-lowest flex overflow-hidden border border-outline-variant rounded-[4px]"
        role="img"
        aria-label={`${mirrorPct}% Mirror, ${commonPct}% Common`}
      >
        {totalSpecies > 0 && (
          <>
            <div className="h-full bg-primary" style={{ width: `${mirrorPct}%` }} />
            <div className="h-full bg-secondary" style={{ width: `${commonPct}%` }} />
          </>
        )}
      </div>

      <p className="font-body text-label-sm text-on-surface-variant">
        {formatCarpRatio(mirrorCount, commonCount)}
      </p>

      <div className="grid grid-cols-3 gap-gutter-sm pt-gutter-xs">
        <div className="rounded-sm bg-surface-container-low border border-outline-variant p-gutter-sm flex flex-col gap-gutter-xs">
          <span className="font-headline text-label-sm text-on-surface-variant">{smallLabel}</span>
          <span
            data-testid="split-band-small"
            className="font-mono text-mono-lg text-on-surface tabular-nums leading-none"
          >
            {smallCount}
          </span>
        </div>
        <div className="rounded-sm bg-surface-container-low border border-outline-variant p-gutter-sm flex flex-col gap-gutter-xs">
          <span className="font-headline text-label-sm text-on-surface-variant">{midLabel}</span>
          <span
            data-testid="split-band-mid"
            className="font-mono text-mono-lg text-secondary tabular-nums leading-none"
          >
            {midCount}
          </span>
        </div>
        <div className="rounded-sm bg-surface-container-low border border-outline-variant p-gutter-sm flex flex-col gap-gutter-xs">
          <span className="font-headline text-label-sm text-warning">{bigLabel}</span>
          <span
            data-testid="split-band-big"
            className="font-mono text-mono-lg text-warning tabular-nums leading-none"
          >
            {bigCount}
          </span>
        </div>
      </div>
    </article>
  );
}
