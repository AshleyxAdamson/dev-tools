---
name: ui-smell-review
description: Review a rendered web or app interface for UI smells. Use to critique mockups, review frontend work, or improve interface copy, status indicators, visual hierarchy, and motion.
---

# UI smell review

Identify the audience, what they came to do, and any existing design system. Inspect the rendered screen at the sizes people use. Use the supplied mockup or screenshot when the live UI is unavailable. Follow the main task and check relevant states when the interface is interactive. Mark findings that depend on behavior you could not verify.

## What to look for

- **Labels and copy.** Look for headings with redundant overlines, decorative numbering, instructions that repeat a button, marketing copy inside routine workflows, and labels borrowed from the implementation. Keep wording that helps people act or make a decision, including privacy or technical details where they matter.
- **Status and motion.** Check that badges, spinners, and live indicators reflect real states. Use motion when it helps people notice or understand a change. A pulsing dot on a static dashboard suggests activity the user cannot act on.
- **Hierarchy and grouping.** See whether the main action and important content stand out. Repeated cards, nested outlines, and decorative icons can give everything equal weight. Use type, spacing, and dividers when they communicate the grouping more clearly.
- **Visual defaults.** Check whether the palette, typography, gradients, and effects fit the product, brief, and design system. Treat familiar aesthetics as prompts to inspect the choice. Keep choices that serve the work.

For each finding, name the screen or state, the observed issue, its effect on the user, and a concrete change. Lead with issues that affect task completion, comprehension, or confidence in the current state. When asked to make fixes, recheck the affected UI in the same workflow.

[Source for the smell examples](https://gist.github.com/birep/bb865b2799d3f86d55fde62d7911afbb)
