import { useEffect, useId, useState } from "react";
import {
  gramsToKg,
  gramsToLbOz,
  kgToGrams,
  lbOzToGrams,
  type WeightUnit,
} from "../utils/formatting";
import { PixelIcon } from "./icons/PixelIcons";

export const DEFAULT_WEIGHT_GRAMS_LB = lbOzToGrams(15, 0); // 15 lb 00 oz (6804 g)
export const DEFAULT_WEIGHT_GRAMS_KG = kgToGrams(7.0); // 7.00 kg (7000 g)

export function getDefaultCatchWeightGrams(unit: WeightUnit): number {
  return unit === "kg" ? DEFAULT_WEIGHT_GRAMS_KG : DEFAULT_WEIGHT_GRAMS_LB;
}

export interface WeightPadProps {
  readonly valueGrams: number;
  readonly onChangeGrams: (grams: number) => void;
  readonly unit: WeightUnit;
  readonly disabled?: boolean;
  readonly label?: string;
  readonly error?: string | null;
}

function formatOzDraft(oz: number): string {
  return String(Math.max(0, Math.min(15, Math.trunc(oz)))).padStart(2, "0");
}

/**
 * Wet-thumb Emerald Sonar Weight Pad (40px VT323 tabular-nums, 52px -/+ steppers).
 *
 * Steps cleanly by 4 oz in lb/oz mode and 0.10 kg in kg mode while allowing direct
 * typing and always emitting canonical integer weight_grams.
 */
export function WeightPad({
  valueGrams,
  onChangeGrams,
  unit,
  disabled = false,
  label = "Weight",
  error = null,
}: WeightPadProps) {
  const baseId = useId();
  const [lbDraft, setLbDraft] = useState<string>(() => String(gramsToLbOz(valueGrams)[0]));
  const [ozDraft, setOzDraft] = useState<string>(() => formatOzDraft(gramsToLbOz(valueGrams)[1]));
  const [kgDraft, setKgDraft] = useState<string>(() => gramsToKg(valueGrams).toFixed(2));
  const [isEditingLb, setIsEditingLb] = useState(false);
  const [isEditingOz, setIsEditingOz] = useState(false);
  const [isEditingKg, setIsEditingKg] = useState(false);

  // Sync displayed drafts whenever valueGrams or unit changes externally (e.g. steppers, toggle, reset).
  useEffect(() => {
    const [lbs, oz] = gramsToLbOz(Math.max(0, valueGrams));
    if (!isEditingLb) {
      setLbDraft(String(lbs));
    }
    if (!isEditingOz) {
      setOzDraft(formatOzDraft(oz));
    }
    if (!isEditingKg) {
      setKgDraft(gramsToKg(Math.max(0, valueGrams)).toFixed(2));
    }
  }, [valueGrams, unit, isEditingLb, isEditingOz, isEditingKg]);

  const handleStep = (direction: -1 | 1) => {
    if (disabled) {
      return;
    }
    setIsEditingLb(false);
    setIsEditingOz(false);
    setIsEditingKg(false);

    if (unit === "kg") {
      const currentKg = gramsToKg(Math.max(0, valueGrams));
      const nextKg = Math.max(0.1, Math.min(70, Number((currentKg + direction * 0.1).toFixed(2))));
      onChangeGrams(kgToGrams(nextKg));
      return;
    }

    const [lbs, oz] = gramsToLbOz(Math.max(0, valueGrams));
    const currentTotalOz = lbs * 16 + oz;
    const nextTotalOz = Math.max(4, Math.min(150 * 16, currentTotalOz + direction * 4));
    const nextLb = Math.floor(nextTotalOz / 16);
    const nextOz = nextTotalOz % 16;
    onChangeGrams(lbOzToGrams(nextLb, nextOz));
  };

  const commitLbOz = (nextLbText: string, nextOzText: string) => {
    const parsedLb = Number.parseInt(nextLbText, 10);
    const parsedOz = Number.parseInt(nextOzText, 10);
    const safeLb = Number.isFinite(parsedLb) ? Math.max(0, Math.min(150, parsedLb)) : 0;
    const safeOz = Number.isFinite(parsedOz) ? Math.max(0, Math.min(15, parsedOz)) : 0;
    onChangeGrams(lbOzToGrams(safeLb, safeOz));
  };

  const commitKg = (nextKgText: string) => {
    const parsedKg = Number.parseFloat(nextKgText);
    const safeKg = Number.isFinite(parsedKg) ? Math.max(0, Math.min(70, parsedKg)) : 0;
    onChangeGrams(kgToGrams(safeKg));
  };

  return (
    <section
      aria-label={label}
      className={`rounded-lg bg-surface-container-low border ${
        error ? "border-danger" : "border-outline-variant"
      } p-gutter-md flex flex-col gap-gutter-xs`}
    >
      <div className="flex items-center justify-between gap-gutter-sm">
        <button
          type="button"
          disabled={disabled}
          aria-label="Decrease weight"
          onClick={() => handleStep(-1)}
          className="w-stepper-size h-stepper-size rounded-sm bg-surface-container-high text-primary border border-outline flex items-center justify-center shrink-0 transition-transform duration-100 active:scale-[0.98] disabled:opacity-50"
        >
          <PixelIcon name="ui-minus" size={20} />
        </button>

        <div className="flex flex-col items-center gap-gutter-xs min-w-0">
          <span className="font-label text-label-sm text-on-surface-variant uppercase">
            {label}
          </span>

          {unit === "lb" ? (
            <div className="flex items-center gap-gutter-xs" data-testid="weight-lb-inputs">
              <input
                id={`${baseId}-lb`}
                type="number"
                inputMode="numeric"
                min={0}
                max={150}
                disabled={disabled}
                aria-label="Pounds"
                value={lbDraft}
                onFocus={() => setIsEditingLb(true)}
                onChange={(e) => {
                  const val = e.target.value;
                  setLbDraft(val);
                  commitLbOz(val, ozDraft);
                }}
                onBlur={() => {
                  setIsEditingLb(false);
                  const [lbs] = gramsToLbOz(Math.max(0, valueGrams));
                  setLbDraft(String(lbs));
                }}
                className="w-16 px-gutter-xs min-h-touch-min text-center bg-surface-container rounded-sm border border-outline-variant font-display text-display-lg text-on-surface tabular-nums focus:border-primary disabled:opacity-50"
              />
              <span className="font-mono text-mono-md text-on-surface-variant">lb</span>
              <input
                id={`${baseId}-oz`}
                type="number"
                inputMode="numeric"
                min={0}
                max={15}
                disabled={disabled}
                aria-label="Ounces"
                value={ozDraft}
                onFocus={() => setIsEditingOz(true)}
                onChange={(e) => {
                  const val = e.target.value;
                  setOzDraft(val);
                  commitLbOz(lbDraft, val);
                }}
                onBlur={() => {
                  setIsEditingOz(false);
                  const [, oz] = gramsToLbOz(Math.max(0, valueGrams));
                  setOzDraft(formatOzDraft(oz));
                }}
                className="w-16 px-gutter-xs min-h-touch-min text-center bg-surface-container rounded-sm border border-outline-variant font-display text-display-lg text-on-surface tabular-nums focus:border-primary disabled:opacity-50"
              />
              <span className="font-mono text-mono-md text-on-surface-variant">oz</span>
            </div>
          ) : (
            <div className="flex items-center gap-gutter-xs" data-testid="weight-kg-inputs">
              <input
                id={`${baseId}-kg`}
                type="number"
                inputMode="decimal"
                step="0.01"
                min={0}
                max={70}
                disabled={disabled}
                aria-label="Kilograms"
                value={kgDraft}
                onFocus={() => setIsEditingKg(true)}
                onChange={(e) => {
                  const val = e.target.value;
                  setKgDraft(val);
                  commitKg(val);
                }}
                onBlur={() => {
                  setIsEditingKg(false);
                  setKgDraft(gramsToKg(Math.max(0, valueGrams)).toFixed(2));
                }}
                className="w-28 px-gutter-xs min-h-touch-min text-center bg-surface-container rounded-sm border border-outline-variant font-display text-display-lg text-on-surface tabular-nums focus:border-primary disabled:opacity-50"
              />
              <span className="font-mono text-mono-md text-on-surface-variant">kg</span>
            </div>
          )}
        </div>

        <button
          type="button"
          disabled={disabled}
          aria-label="Increase weight"
          onClick={() => handleStep(1)}
          className="w-stepper-size h-stepper-size rounded-sm bg-surface-container-high text-primary border border-outline flex items-center justify-center shrink-0 transition-transform duration-100 active:scale-[0.98] disabled:opacity-50"
        >
          <PixelIcon name="ui-plus" size={20} />
        </button>
      </div>

      {error && (
        <p role="alert" className="font-body text-label-sm text-danger text-center">
          {error}
        </p>
      )}
    </section>
  );
}
