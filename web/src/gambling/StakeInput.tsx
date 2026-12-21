/** The stake typed in, or null when it isn't a whole number of credits the viewer has. */
export function validStake(text: string, balance: number): number | null {
  const value = /^\d{1,12}$/.test(text.trim()) ? Number(text) : 0;
  return value >= 1 && value <= balance ? value : null;
}

export function StakeInput({ value, onChange, balance, disabled }: { value: string; onChange: (value: string) => void; balance: number; disabled?: boolean }) {
  const bad = value !== "" && validStake(value, balance) === null;
  return (
    <div className="stake">
      <label>
        <span className="label">Stake</span>
        <input type="text" inputMode="numeric" autoComplete="off" value={value} disabled={disabled} aria-invalid={bad} onChange={(event) => onChange(event.target.value)} />
      </label>
      {[10, 25, 50].map((amount) => (
        <button key={amount} type="button" className="chip-stake" disabled={disabled || amount > balance} onClick={() => onChange(String(amount))}>{amount}</button>
      ))}
      <button type="button" className="chip-stake" disabled={disabled || balance < 1} onClick={() => onChange(String(balance))}>All in</button>
      {bad && <span className="red small stake-bad">Enter a whole number up to {balance.toLocaleString()}.</span>}
    </div>
  );
}
