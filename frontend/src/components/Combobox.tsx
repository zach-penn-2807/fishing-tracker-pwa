import { useEffect, useId, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { PixelIcon, type PixelIconName } from "./icons/PixelIcons";

export interface ComboboxProps {
  readonly id?: string;
  readonly name?: string;
  readonly label: string;
  readonly icon?: PixelIconName;
  readonly value: string;
  readonly onChange: (value: string) => void;
  readonly options: readonly string[];
  readonly placeholder?: string;
  readonly required?: boolean;
  readonly disabled?: boolean;
  readonly error?: string | null;
  readonly compact?: boolean;
}

/**
 * Wet-thumb (>=48-56px, >=16px font) autocomplete combobox for Lake, Swim, Bait, and Rig.
 *
 * Allows picking any known option or typing a brand-new value freely.
 * Consumes Escape when the suggestion list is open so an enclosing modal <dialog> stays open.
 */
export function Combobox({
  id: providedId,
  name,
  label,
  icon,
  value,
  onChange,
  options,
  placeholder,
  required = false,
  disabled = false,
  error = null,
  compact = false,
}: ComboboxProps) {
  const autoId = useId();
  const inputId = providedId ?? `combo-${autoId}`;
  const listboxId = `${inputId}-listbox`;
  const errorId = `${inputId}-error`;

  const [isOpen, setIsOpen] = useState(false);
  const [showAll, setShowAll] = useState(false);
  const [highlightedIndex, setHighlightedIndex] = useState(-1);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);

  const uniqueOptions = useMemo(() => {
    const seen = new Set<string>();
    const list: string[] = [];
    for (const raw of options) {
      const cleaned = raw.trim();
      if (!cleaned) {
        continue;
      }
      const key = cleaned.toLowerCase();
      if (!seen.has(key)) {
        seen.add(key);
        list.push(cleaned);
      }
    }
    return list;
  }, [options]);

  const filteredOptions = useMemo(() => {
    const query = value.trim().toLowerCase();
    if (showAll || !query) {
      return uniqueOptions;
    }
    return uniqueOptions.filter((opt) => opt.toLowerCase().includes(query));
  }, [uniqueOptions, value, showAll]);

  useEffect(() => {
    if (!isOpen) {
      return;
    }
    const handleOutsideClick = (event: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
        setIsOpen(false);
        setHighlightedIndex(-1);
      }
    };
    document.addEventListener("mousedown", handleOutsideClick);
    return () => document.removeEventListener("mousedown", handleOutsideClick);
  }, [isOpen]);

  const selectOption = (opt: string) => {
    onChange(opt);
    setIsOpen(false);
    setShowAll(false);
    setHighlightedIndex(-1);
    inputRef.current?.focus();
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.nativeEvent.isComposing) {
      return;
    }
    if (event.key === "ArrowDown") {
      event.preventDefault();
      if (!isOpen) {
        setIsOpen(true);
        setShowAll(false);
        setHighlightedIndex(0);
      } else if (filteredOptions.length > 0) {
        setHighlightedIndex((prev) => (prev + 1) % filteredOptions.length);
      }
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      if (isOpen && filteredOptions.length > 0) {
        setHighlightedIndex((prev) =>
          prev <= 0 ? filteredOptions.length - 1 : prev - 1,
        );
      }
    } else if (event.key === "Enter" && isOpen && highlightedIndex >= 0) {
      const chosen = filteredOptions[highlightedIndex];
      if (chosen) {
        event.preventDefault();
        selectOption(chosen);
      }
    } else if (event.key === "Escape" && isOpen) {
      event.preventDefault();
      event.stopPropagation();
      setIsOpen(false);
      setHighlightedIndex(-1);
    }
  };

  const listVisible = isOpen && filteredOptions.length > 0 && !disabled;
  const inputHeightClass = compact ? "min-h-touch-min" : "min-h-[56px]";

  return (
    <div ref={containerRef} className="flex flex-col gap-gutter-xs relative">
      <label
        htmlFor={inputId}
        className="font-label text-label-md text-on-surface-variant inline-flex items-center gap-gutter-xs"
      >
        {icon && <PixelIcon name={icon} size={14} />}
        <span>
          {label}
          {required && (
            <span className="text-primary ml-1" aria-hidden="true">
              *
            </span>
          )}
        </span>
      </label>

      <div className="relative flex items-center">
        <input
          ref={inputRef}
          id={inputId}
          name={name}
          type="text"
          value={value}
          disabled={disabled}
          required={required}
          autoComplete="off"
          enterKeyHint="next"
          role="combobox"
          aria-autocomplete="list"
          aria-expanded={listVisible}
          aria-controls={listboxId}
          aria-invalid={error ? "true" : undefined}
          aria-describedby={error ? errorId : undefined}
          placeholder={placeholder}
          onFocus={() => {
            if (!disabled && uniqueOptions.length > 0) {
              setIsOpen(true);
              setShowAll(true);
            }
          }}
          onChange={(e) => {
            onChange(e.target.value);
            setIsOpen(true);
            setShowAll(false);
            setHighlightedIndex(-1);
          }}
          onKeyDown={handleKeyDown}
          className={`${inputHeightClass} w-full rounded bg-surface-container text-on-surface placeholder:text-on-surface-variant/60 font-body text-body-md pl-gutter-md pr-12 border ${
            error ? "border-danger" : "border-outline-variant"
          } focus:border-primary disabled:opacity-50`}
        />

        {uniqueOptions.length > 0 && (
          <button
            type="button"
            disabled={disabled}
            aria-label={`Toggle ${label.toLowerCase()} suggestions`}
            onClick={() => {
              if (listVisible) {
                setIsOpen(false);
                setHighlightedIndex(-1);
              } else {
                setIsOpen(true);
                setShowAll(true);
                inputRef.current?.focus();
              }
            }}
            className="absolute inset-y-0 right-0 min-w-touch-min flex items-center justify-center text-on-surface-variant hover:text-primary disabled:opacity-50"
          >
            <PixelIcon name="ui-chevron-down" size={14} />
          </button>
        )}
      </div>

      {listVisible && (
        <ul
          id={listboxId}
          role="listbox"
          aria-label={`${label} suggestions`}
          className="rounded bg-surface-container-high border border-outline overflow-y-auto max-h-52 flex flex-col divide-y divide-outline-variant shadow-lg z-30"
        >
          {filteredOptions.map((opt, idx) => {
            const isSelected = opt.toLowerCase() === value.trim().toLowerCase();
            const isHighlighted = idx === highlightedIndex;
            return (
              <li key={opt} role="option" aria-selected={isSelected}>
                <button
                  type="button"
                  onMouseDown={(e) => e.preventDefault()}
                  onClick={() => selectOption(opt)}
                  className={`w-full min-h-touch-min px-gutter-md text-left font-body text-body-md flex items-center justify-between gap-gutter-sm ${
                    isHighlighted || isSelected
                      ? "bg-surface-container-highest text-primary"
                      : "text-on-surface hover:bg-surface-container-highest"
                  }`}
                >
                  <span className="truncate">{opt}</span>
                  {isSelected && <PixelIcon name="ui-check" size={14} />}
                </button>
              </li>
            );
          })}
        </ul>
      )}

      {error && (
        <p id={errorId} role="alert" className="font-body text-label-sm text-danger">
          {error}
        </p>
      )}
    </div>
  );
}
