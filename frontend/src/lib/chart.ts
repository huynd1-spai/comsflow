/**
 * Chart series colours, in fixed order. The first is the bright brand orange. Checked with the dataviz palette
 * validator on white: colour-blind separation passes; the orange is under 3:1 against white, so every chart that
 * uses it also has a legend or axis labels and its numbers in a table or list. Grid and tooltip styles: index.css.
 */
export const SERIES = ['#f97316', '#2a78d6', '#12a58c', '#7a5af8', '#d1457a', '#5b8c1a'] as const

/** Everything that is "the rest": folded categories and reference lines. */
export const MUTED = '#9ca3af'

/** Reserved for state, never for "series number n". Always paired with a text label. */
export const STATUS = { good: '#15803d', warning: '#f59e0b', info: '#1d4ed8', bad: '#b91c1c' } as const
