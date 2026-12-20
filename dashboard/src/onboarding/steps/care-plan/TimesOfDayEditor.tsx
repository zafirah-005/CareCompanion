interface Props {
  value: string[];
  onChange: (times: string[]) => void;
}

export function TimesOfDayEditor({ value, onChange }: Props) {
  const addTime = () => onChange([...value, "08:00"]);
  const updateTime = (index: number, time: string) =>
    onChange(value.map((t, i) => (i === index ? time : t)));
  const removeTime = (index: number) => onChange(value.filter((_, i) => i !== index));

  return (
    <div className="times-of-day">
      {value.map((time, index) => (
        <span key={index} className="time-chip">
          <input
            type="time"
            value={time}
            onChange={(e) => updateTime(index, e.target.value)}
            aria-label="Time of day"
          />
          <button type="button" onClick={() => removeTime(index)} aria-label="Remove time">
            ×
          </button>
        </span>
      ))}
      <button type="button" onClick={addTime}>
        + Add time
      </button>
    </div>
  );
}
