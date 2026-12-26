import { ready, broke } from './kit.js'
// (main.js can export `started`, a promise: older Android WebViews don't know top-level await)
import('../main.js').then(m => m.started).then(ready, broke)
