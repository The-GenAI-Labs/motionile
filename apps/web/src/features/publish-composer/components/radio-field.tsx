import type { ReactNode } from "react";

interface RadioOption {
  value: string;
  label: string;
  disabled?: boolean;
  description?: ReactNode;
}

interface RadioFieldProps {
  name: string;
  legend: string;
  value: string | null;
  options: readonly RadioOption[];
  error?: string | undefined;
  hint?: ReactNode;
  notes?: ReactNode;
  onChange: (value: string) => void;
}

export function RadioField({
  name,
  legend,
  value,
  options,
  error,
  hint,
  notes,
  onChange,
}: RadioFieldProps) {
  const messageId = `${name}-message`;
  return (
    <fieldset className="space-y-2" aria-describedby={error === undefined ? undefined : messageId}>
      <legend className="text-sm font-medium">{legend}</legend>
      {hint === undefined ? null : <p className="text-xs text-muted-foreground">{hint}</p>}
      <div className="grid gap-2">
        {options.map((option) => {
          const id = `${name}-${option.value}`;
          return (
            <div key={option.value} className="flex items-start gap-2">
              <input
                id={id}
                type="radio"
                name={name}
                value={option.value}
                checked={value === option.value}
                disabled={option.disabled === true}
                className="mt-1 size-4 accent-primary outline-none focus-visible:ring-[3px] focus-visible:ring-ring"
                onChange={() => {
                  onChange(option.value);
                }}
              />
              <label htmlFor={id} className="text-sm">
                {option.label}
                {option.description === undefined ? null : (
                  <span className="block text-xs text-muted-foreground">{option.description}</span>
                )}
              </label>
            </div>
          );
        })}
      </div>
      {notes}
      {error === undefined ? null : (
        <p id={messageId} role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
    </fieldset>
  );
}
