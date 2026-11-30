/**
 * Chart series colours. `SERIES` is a categorical set used in this fixed order (checked with the dataviz palette
 * validator on white: lightness, chroma, colour-blind separation and 3:1 contrast all pass for the six hues).
 * Grid, axis and tooltip styling is global, in index.css.
 */
export const SERIES = ['#eb690b', '#2a78d6', '#12a58c', '#7a5af8', '#d1457a', '#5b8c1a'] as const

/** Everything that is "the rest": folded categories and reference lines. */
export const MUTED = '#98a2b3'

/** Reserved for state, never for "series number n". Always paired with a text label. */
export const STATUS = { good: '#079455', warning: '#dc8a04', info: '#1570cd', bad: '#d92d20' } as const
