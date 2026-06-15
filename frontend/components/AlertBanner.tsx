export default function AlertBanner({
  message,
  variant = 'error',
}: {
  message: string
  variant?: 'error' | 'info'
}) {
  if (!message) return null
  const styles =
    variant === 'error'
      ? 'mb-6 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700'
      : 'mb-4 rounded-lg bg-slate-100 px-4 py-2 text-sm text-slate-600'
  return <div className={styles}>{message}</div>
}
