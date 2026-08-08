import type { ReactNode } from "react"
import { motion, useReducedMotion, type Variants } from "motion/react"

/**
 * Fades and slides a section in once it scrolls into view. Every place in
 * the app that wants scroll-reveal uses this instead of hand-rolled
 * `motion.div` variants, so the timing/easing stays consistent and
 * `prefers-reduced-motion` is handled in exactly one place.
 */
export function Reveal({
  children,
  delay = 0,
  className,
  as = "div",
}: {
  children: ReactNode
  delay?: number
  className?: string
  as?: "div" | "section"
}) {
  const shouldReduceMotion = useReducedMotion()

  const variants: Variants = shouldReduceMotion
    ? { hidden: { opacity: 1, y: 0 }, visible: { opacity: 1, y: 0 } }
    : { hidden: { opacity: 0, y: 16 }, visible: { opacity: 1, y: 0 } }

  const MotionTag = as === "section" ? motion.section : motion.div

  return (
    <MotionTag
      className={className}
      initial="hidden"
      whileInView="visible"
      viewport={{ once: true, margin: "-80px" }}
      variants={variants}
      transition={{ duration: shouldReduceMotion ? 0 : 0.45, delay, ease: "easeOut" }}
    >
      {children}
    </MotionTag>
  )
}
