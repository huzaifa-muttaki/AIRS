import type { ReactNode } from "react"
import { motion, useReducedMotion, type Variants } from "motion/react"

/**
 * Wraps a group of children (e.g. a card grid) so they reveal with a
 * small stagger instead of all at once. Pair with `StaggerItem` for each
 * child — the parent orchestrates timing, children just declare the
 * hidden/visible shape.
 */
export function Stagger({
  children,
  className,
  staggerDelay = 0.08,
}: {
  children: ReactNode
  className?: string
  staggerDelay?: number
}) {
  const shouldReduceMotion = useReducedMotion()

  const container: Variants = {
    hidden: {},
    visible: {
      transition: shouldReduceMotion
        ? {}
        : { staggerChildren: staggerDelay, delayChildren: 0.05 },
    },
  }

  return (
    <motion.div
      className={className}
      initial="hidden"
      whileInView="visible"
      viewport={{ once: true, margin: "-80px" }}
      variants={container}
    >
      {children}
    </motion.div>
  )
}

export function StaggerItem({ children, className }: { children: ReactNode; className?: string }) {
  const shouldReduceMotion = useReducedMotion()

  const item: Variants = shouldReduceMotion
    ? { hidden: { opacity: 1, y: 0 }, visible: { opacity: 1, y: 0 } }
    : { hidden: { opacity: 0, y: 14 }, visible: { opacity: 1, y: 0 } }

  return (
    <motion.div
      className={className}
      variants={item}
      transition={{ duration: shouldReduceMotion ? 0 : 0.4, ease: "easeOut" }}
    >
      {children}
    </motion.div>
  )
}
