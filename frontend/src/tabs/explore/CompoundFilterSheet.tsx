import { useEffect, useMemo, useState, type FormEvent } from "react";
import type { CarpType, RodPosition } from "../../api/client";
import { BottomSheet } from "../../components/BottomSheet";
import { PixelIcon } from "../../components/icons/PixelIcons";
import { kgToGrams, lbOzToGrams, type WeightUnit } from "../../utils/formatting";
import {
  MOON_PHASES,
  PRESSURE_TRENDS,
  UK_SEASONS,
  WEIGHT_PRESET_13_6KG_GRAMS,
  WEIGHT_PRESET_20LB_GRAMS,
  WEIGHT_PRESET_30LB_GRAMS,
  WEIGHT_PRESET_9KG_GRAMS,
  WIND_DIRECTIONS,
  countActiveFilters,
  createEmptyFilterState,
  toggleStringSelection,
  type CompoundFilterState,
} from "./filterUtils";

export interface CompoundFilterSheetProps {
  readonly open: boolean;
  readonly onClose: () => void;
  readonly value: CompoundFilterState;
  readonly onApply: (next: CompoundFilterState) => void;
  readonly lakes: readonly string[];
  readonly swimsByLake: Readonly<Record<string, readonly string[]>>;
  readonly baits: readonly string[];
  readonly rigs: readonly string[];
  readonly weightUnit: WeightUnit;
}

const ROD_OPTIONS: readonly {
  readonly value: RodPosition;
  readonly icon: "rod-left" | "rod-middle" | "rod-right";
}[] = [
  { value: "Left", icon: "rod-left" },
  { value: "Middle", icon: "rod-middle" },
  { value: "Right", icon: "rod-right" },
];

const LB_PER_GRAM = 1 / (28.349523125 * 16);

function gramsToInputString(grams: number | null, unit: WeightUnit): string {
  if (grams === null || !Number.isFinite(grams)) {
    return "";
  }
  const value = unit === "kg" ? grams / 1000 : grams * LB_PER_GRAM;
  return Number(value.toFixed(2)).toString();
}

function inputStringToGrams(raw: string, unit: WeightUnit): number | null {
  const cleaned = raw.trim();
  if (!cleaned) {
    return null;
  }
  const parsed = Number.parseFloat(cleaned);
  if (!Number.isFinite(parsed) || parsed < 0) {
    return null;
  }
  return unit === "kg" ? kgToGrams(parsed) : lbOzToGrams(parsed, 0);
}

function chipClass(active: boolean): string {
  return `min-h-touch-min px-gutter-md rounded-sm border font-headline text-label-sm inline-flex items-center justify-center gap-gutter-xs transition-colors duration-100 active:scale-[0.98] ${
    active
      ? "bg-primary text-on-primary border-primary"
      : "bg-surface-container text-on-surface border-outline-variant hover:border-outline"
  }`;
}

export function CompoundFilterSheet({
  open,
  onClose,
  value,
  onApply,
  lakes,
  swimsByLake,
  baits,
  rigs,
  weightUnit,
}: CompoundFilterSheetProps) {
  const [draft, setDraft] = useState<CompoundFilterState>(value);
  const [minText, setMinText] = useState<string>("");
  const [maxText, setMaxText] = useState<string>("");
  const [validationError, setValidationError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) {
      return;
    }
    setDraft({
      lakes: [...value.lakes],
      swims: [...value.swims],
      carpTypes: [...value.carpTypes],
      rods: [...value.rods],
      baits: [...value.baits],
      rigs: [...value.rigs],
      seasons: [...value.seasons],
      moonPhases: [...value.moonPhases],
      pressureTrends: [...value.pressureTrends],
      windDirections: [...value.windDirections],
      minGrams: value.minGrams,
      maxGrams: value.maxGrams,
      dateFrom: value.dateFrom,
      dateTo: value.dateTo,
      hasPhotoOnly: value.hasPhotoOnly,
    });
    setMinText(gramsToInputString(value.minGrams, weightUnit));
    setMaxText(gramsToInputString(value.maxGrams, weightUnit));
    setValidationError(null);
  }, [open, value, weightUnit]);

  const availableSwims = useMemo(() => {
    const seen = new Set<string>();
    const list: string[] = [];
    const addUnique = (raw: string) => {
      const cleaned = raw.trim();
      const key = cleaned.toLowerCase();
      if (cleaned && !seen.has(key)) {
        seen.add(key);
        list.push(cleaned);
      }
    };

    if (draft.lakes.length > 0) {
      const selectedKeys = new Set(draft.lakes.map((l) => l.trim().toLowerCase()));
      for (const [lakeName, swims] of Object.entries(swimsByLake)) {
        if (selectedKeys.has(lakeName.trim().toLowerCase())) {
          for (const swim of swims) {
            addUnique(swim);
          }
        }
      }
    } else {
      for (const swims of Object.values(swimsByLake)) {
        for (const swim of swims) {
          addUnique(swim);
        }
      }
    }

    // Always keep any currently selected swim visible so the user can uncheck it.
    for (const selected of draft.swims) {
      addUnique(selected);
    }
    return list;
  }, [draft.lakes, draft.swims, swimsByLake]);

  const weightPresets =
    weightUnit === "kg"
      ? [
          { label: "9 kg+", grams: WEIGHT_PRESET_9KG_GRAMS },
          { label: "13.6 kg+", grams: WEIGHT_PRESET_13_6KG_GRAMS },
        ]
      : [
          { label: "20 lb+", grams: WEIGHT_PRESET_20LB_GRAMS },
          { label: "30 lb+", grams: WEIGHT_PRESET_30LB_GRAMS },
        ];

  const activeDraftCount = countActiveFilters(draft);

  const handleResetDraft = () => {
    setDraft(createEmptyFilterState());
    setMinText("");
    setMaxText("");
    setValidationError(null);
  };

  const handleApply = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const minTrimmed = minText.trim();
    const maxTrimmed = maxText.trim();
    const nextMin =
      minTrimmed === ""
        ? null
        : draft.minGrams !== null && gramsToInputString(draft.minGrams, weightUnit) === minTrimmed
          ? draft.minGrams
          : inputStringToGrams(minTrimmed, weightUnit);
    const nextMax =
      maxTrimmed === ""
        ? null
        : draft.maxGrams !== null && gramsToInputString(draft.maxGrams, weightUnit) === maxTrimmed
          ? draft.maxGrams
          : inputStringToGrams(maxTrimmed, weightUnit);

    if (minTrimmed !== "" && nextMin === null) {
      setValidationError(`Minimum weight must be a valid non-negative number in ${weightUnit}.`);
      return;
    }
    if (maxTrimmed !== "" && nextMax === null) {
      setValidationError(`Maximum weight must be a valid non-negative number in ${weightUnit}.`);
      return;
    }
    if (nextMin !== null && nextMax !== null && nextMin > nextMax) {
      setValidationError("Minimum weight cannot be greater than maximum weight.");
      return;
    }
    if (draft.dateFrom && draft.dateTo && draft.dateFrom > draft.dateTo) {
      setValidationError("Date From cannot be later than Date To.");
      return;
    }

    setValidationError(null);
    onApply({
      ...draft,
      minGrams: nextMin,
      maxGrams: nextMax,
    });
    onClose();
  };

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      title="Compound Filters"
      icon="ui-filter"
      testId="compound-filter-sheet"
      badge={
        <span className="font-mono text-mono-md text-secondary bg-surface-container border border-outline-variant px-gutter-sm py-[2px] rounded-sm tabular-nums">
          {activeDraftCount} active
        </span>
      }
    >
      <form onSubmit={handleApply} noValidate className="flex flex-col gap-gutter-lg">
        {validationError && (
          <p
            role="alert"
            data-testid="filter-validation-error"
            className="rounded bg-surface-container-lowest border border-danger px-gutter-md py-gutter-sm font-body text-label-sm text-danger"
          >
            {validationError}
          </p>
        )}

        {/* Lake */}
        {lakes.length > 0 && (
          <fieldset className="flex flex-col gap-gutter-sm border-0 p-0 m-0">
            <legend className="font-headline text-label-md text-on-surface-variant uppercase mb-gutter-xs">
              Lake
            </legend>
            <div className="flex flex-wrap gap-gutter-sm">
              {lakes.map((lake) => {
                const active = draft.lakes.includes(lake);
                return (
                  <button
                    key={lake}
                    type="button"
                    aria-pressed={active}
                    onClick={() =>
                      setDraft((prev) => ({
                        ...prev,
                        lakes: toggleStringSelection(prev.lakes, lake),
                      }))
                    }
                    className={chipClass(active)}
                  >
                    {lake}
                  </button>
                );
              })}
            </div>
          </fieldset>
        )}

        {/* Swim */}
        {availableSwims.length > 0 && (
          <fieldset className="flex flex-col gap-gutter-sm border-0 p-0 m-0">
            <legend className="font-headline text-label-md text-on-surface-variant uppercase mb-gutter-xs">
              Swim
            </legend>
            <div className="flex flex-wrap gap-gutter-sm">
              {availableSwims.map((swim) => {
                const active = draft.swims.includes(swim);
                return (
                  <button
                    key={swim}
                    type="button"
                    aria-pressed={active}
                    onClick={() =>
                      setDraft((prev) => ({
                        ...prev,
                        swims: toggleStringSelection(prev.swims, swim),
                      }))
                    }
                    className={chipClass(active)}
                  >
                    {swim}
                  </button>
                );
              })}
            </div>
          </fieldset>
        )}

        {/* Carp Type */}
        <fieldset className="flex flex-col gap-gutter-sm border-0 p-0 m-0">
          <legend className="font-headline text-label-md text-on-surface-variant uppercase mb-gutter-xs">
            Carp Type
          </legend>
          <div className="grid grid-cols-2 gap-gutter-sm">
            {(["Mirror", "Common"] as const satisfies readonly CarpType[]).map((species) => {
              const active = draft.carpTypes.includes(species);
              return (
                <button
                  key={species}
                  type="button"
                  aria-pressed={active}
                  onClick={() =>
                    setDraft((prev) => ({
                      ...prev,
                      carpTypes: toggleStringSelection(prev.carpTypes, species),
                    }))
                  }
                  className={chipClass(active)}
                >
                  <span className="bg-surface-container-lowest rounded-sm px-[4px] py-[2px] flex items-center justify-center border border-outline-variant">
                    <PixelIcon
                      name={species === "Mirror" ? "carp-mirror" : "carp-common"}
                      size={16}
                    />
                  </span>
                  <span>{species}</span>
                </button>
              );
            })}
          </div>
        </fieldset>

        {/* Rod */}
        <fieldset className="flex flex-col gap-gutter-sm border-0 p-0 m-0">
          <legend className="font-headline text-label-md text-on-surface-variant uppercase mb-gutter-xs">
            Rod
          </legend>
          <div className="grid grid-cols-3 gap-gutter-sm">
            {ROD_OPTIONS.map((item) => {
              const active = draft.rods.includes(item.value);
              return (
                <button
                  key={item.value}
                  type="button"
                  aria-pressed={active}
                  onClick={() =>
                    setDraft((prev) => ({
                      ...prev,
                      rods: toggleStringSelection(prev.rods, item.value),
                    }))
                  }
                  className={chipClass(active)}
                >
                  <PixelIcon name={item.icon} size={14} />
                  <span>{item.value}</span>
                </button>
              );
            })}
          </div>
        </fieldset>

        {/* Bait */}
        {baits.length > 0 && (
          <fieldset className="flex flex-col gap-gutter-sm border-0 p-0 m-0">
            <legend className="font-headline text-label-md text-on-surface-variant uppercase mb-gutter-xs">
              Bait
            </legend>
            <div className="flex flex-wrap gap-gutter-sm">
              {baits.map((bait) => {
                const active = draft.baits.includes(bait);
                return (
                  <button
                    key={bait}
                    type="button"
                    aria-pressed={active}
                    onClick={() =>
                      setDraft((prev) => ({
                        ...prev,
                        baits: toggleStringSelection(prev.baits, bait),
                      }))
                    }
                    className={chipClass(active)}
                  >
                    {bait}
                  </button>
                );
              })}
            </div>
          </fieldset>
        )}

        {/* Rig */}
        {rigs.length > 0 && (
          <fieldset className="flex flex-col gap-gutter-sm border-0 p-0 m-0">
            <legend className="font-headline text-label-md text-on-surface-variant uppercase mb-gutter-xs">
              Rig
            </legend>
            <div className="flex flex-wrap gap-gutter-sm">
              {rigs.map((rig) => {
                const active = draft.rigs.includes(rig);
                return (
                  <button
                    key={rig}
                    type="button"
                    aria-pressed={active}
                    onClick={() =>
                      setDraft((prev) => ({
                        ...prev,
                        rigs: toggleStringSelection(prev.rigs, rig),
                      }))
                    }
                    className={chipClass(active)}
                  >
                    {rig}
                  </button>
                );
              })}
            </div>
          </fieldset>
        )}

        {/* Season */}
        <fieldset className="flex flex-col gap-gutter-sm border-0 p-0 m-0">
          <legend className="font-headline text-label-md text-on-surface-variant uppercase mb-gutter-xs">
            Season
          </legend>
          <div className="grid grid-cols-2 gap-gutter-sm">
            {UK_SEASONS.map((season) => {
              const active = draft.seasons.includes(season);
              return (
                <button
                  key={season}
                  type="button"
                  aria-pressed={active}
                  onClick={() =>
                    setDraft((prev) => ({
                      ...prev,
                      seasons: toggleStringSelection(prev.seasons, season),
                    }))
                  }
                  className={chipClass(active)}
                >
                  {season}
                </button>
              );
            })}
          </div>
        </fieldset>

        {/* Moon Phase */}
        <fieldset className="flex flex-col gap-gutter-sm border-0 p-0 m-0">
          <legend className="font-headline text-label-md text-on-surface-variant uppercase mb-gutter-xs">
            Moon Phase
          </legend>
          <div className="flex flex-wrap gap-gutter-sm">
            {MOON_PHASES.map((phase) => {
              const active = draft.moonPhases.includes(phase);
              return (
                <button
                  key={phase}
                  type="button"
                  aria-pressed={active}
                  onClick={() =>
                    setDraft((prev) => ({
                      ...prev,
                      moonPhases: toggleStringSelection(prev.moonPhases, phase),
                    }))
                  }
                  className={chipClass(active)}
                >
                  {phase}
                </button>
              );
            })}
          </div>
        </fieldset>

        {/* Pressure Trend & Wind Direction */}
        <fieldset className="flex flex-col gap-gutter-sm border-0 p-0 m-0">
          <legend className="font-headline text-label-md text-on-surface-variant uppercase mb-gutter-xs">
            Pressure Trend
          </legend>
          <div className="grid grid-cols-3 gap-gutter-sm">
            {PRESSURE_TRENDS.map((trend) => {
              const active = draft.pressureTrends.includes(trend);
              return (
                <button
                  key={trend}
                  type="button"
                  aria-pressed={active}
                  onClick={() =>
                    setDraft((prev) => ({
                      ...prev,
                      pressureTrends: toggleStringSelection(prev.pressureTrends, trend),
                    }))
                  }
                  className={chipClass(active)}
                >
                  {trend}
                </button>
              );
            })}
          </div>
        </fieldset>

        <fieldset className="flex flex-col gap-gutter-sm border-0 p-0 m-0">
          <legend className="font-headline text-label-md text-on-surface-variant uppercase mb-gutter-xs">
            Wind Direction
          </legend>
          <div className="grid grid-cols-4 gap-gutter-sm">
            {WIND_DIRECTIONS.map((dir) => {
              const active = draft.windDirections.includes(dir);
              return (
                <button
                  key={dir}
                  type="button"
                  aria-pressed={active}
                  onClick={() =>
                    setDraft((prev) => ({
                      ...prev,
                      windDirections: toggleStringSelection(prev.windDirections, dir),
                    }))
                  }
                  className={chipClass(active)}
                >
                  {dir}
                </button>
              );
            })}
          </div>
        </fieldset>

        {/* Weight Range (Canonical Integer Grams) */}
        <fieldset className="flex flex-col gap-gutter-sm border-0 p-0 m-0">
          <legend className="font-headline text-label-md text-on-surface-variant uppercase mb-gutter-xs">
            Weight ({weightUnit})
          </legend>
          <div className="flex flex-wrap gap-gutter-sm">
            {weightPresets.map((preset) => {
              const active = draft.minGrams === preset.grams;
              return (
                <button
                  key={preset.label}
                  type="button"
                  aria-pressed={active}
                  onClick={() => {
                    const nextMin = active ? null : preset.grams;
                    setDraft((prev) => ({ ...prev, minGrams: nextMin }));
                    setMinText(gramsToInputString(nextMin, weightUnit));
                    setValidationError(null);
                  }}
                  className={chipClass(active)}
                >
                  {preset.label}
                </button>
              );
            })}
          </div>
          <div className="grid grid-cols-2 gap-gutter-sm">
            <label className="flex flex-col gap-gutter-xs">
              <span className="font-label text-label-sm text-on-surface-variant">
                Min ({weightUnit})
              </span>
              <input
                type="number"
                inputMode="decimal"
                step="any"
                min="0"
                value={minText}
                onChange={(e) => {
                  const next = e.target.value;
                  setMinText(next);
                  setDraft((prev) => ({
                    ...prev,
                    minGrams: inputStringToGrams(next, weightUnit),
                  }));
                  setValidationError(null);
                }}
                placeholder="Any"
                className="min-h-touch-min w-full rounded bg-surface-container text-on-surface font-body text-body-md px-gutter-sm border border-outline-variant focus:border-primary focus:outline-none"
              />
            </label>
            <label className="flex flex-col gap-gutter-xs">
              <span className="font-label text-label-sm text-on-surface-variant">
                Max ({weightUnit})
              </span>
              <input
                type="number"
                inputMode="decimal"
                step="any"
                min="0"
                value={maxText}
                onChange={(e) => {
                  const next = e.target.value;
                  setMaxText(next);
                  setDraft((prev) => ({
                    ...prev,
                    maxGrams: inputStringToGrams(next, weightUnit),
                  }));
                  setValidationError(null);
                }}
                placeholder="Any"
                className="min-h-touch-min w-full rounded bg-surface-container text-on-surface font-body text-body-md px-gutter-sm border border-outline-variant focus:border-primary focus:outline-none"
              />
            </label>
          </div>
        </fieldset>

        {/* Date Range & Photos Only */}
        <fieldset className="flex flex-col gap-gutter-sm border-0 p-0 m-0">
          <legend className="font-headline text-label-md text-on-surface-variant uppercase mb-gutter-xs">
            Dates &amp; Media
          </legend>
          <div className="grid grid-cols-2 gap-gutter-sm">
            <label className="flex flex-col gap-gutter-xs">
              <span className="font-label text-label-sm text-on-surface-variant">
                Date From
              </span>
              <input
                type="date"
                value={draft.dateFrom}
                onChange={(e) => {
                  setDraft((prev) => ({ ...prev, dateFrom: e.target.value }));
                  setValidationError(null);
                }}
                className="min-h-touch-min w-full rounded bg-surface-container text-on-surface font-body text-body-md px-gutter-sm border border-outline-variant focus:border-primary focus:outline-none"
              />
            </label>
            <label className="flex flex-col gap-gutter-xs">
              <span className="font-label text-label-sm text-on-surface-variant">
                Date To
              </span>
              <input
                type="date"
                value={draft.dateTo}
                onChange={(e) => {
                  setDraft((prev) => ({ ...prev, dateTo: e.target.value }));
                  setValidationError(null);
                }}
                className="min-h-touch-min w-full rounded bg-surface-container text-on-surface font-body text-body-md px-gutter-sm border border-outline-variant focus:border-primary focus:outline-none"
              />
            </label>
          </div>

          <button
            type="button"
            aria-pressed={draft.hasPhotoOnly}
            onClick={() =>
              setDraft((prev) => ({ ...prev, hasPhotoOnly: !prev.hasPhotoOnly }))
            }
            className={chipClass(draft.hasPhotoOnly)}
          >
            <PixelIcon name="media-camera" size={16} />
            <span>Photos Only</span>
          </button>
        </fieldset>

        {/* Sticky Reset / Apply Action Bar */}
        <div className="sticky bottom-0 -mx-page-margin px-page-margin pt-gutter-md pb-gutter-xs bg-surface-container-low border-t border-outline grid grid-cols-[1fr_2fr] gap-gutter-sm">
          <button
            type="button"
            onClick={handleResetDraft}
            className="min-h-touch-min rounded bg-surface-container text-on-surface border border-outline-variant font-headline text-title-md hover:border-outline active:scale-[0.98]"
          >
            Reset
          </button>
          <button
            type="submit"
            className="min-h-touch-min rounded bg-primary text-on-primary border border-primary font-headline text-title-md uppercase active:scale-[0.98]"
          >
            Apply Filters
          </button>
        </div>
      </form>
    </BottomSheet>
  );
}
