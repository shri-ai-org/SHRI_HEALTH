import { CalendarDays, CreditCard, FlaskConical, FolderHeart, GraduationCap, Mail, Pill, Video } from 'lucide-react'
import { pathEnabled } from '../features'

/*
 * The old home page: eight cards in the old order and to the old destinations, and an "Alerts and
 * Reminders" panel. Each card has its area's colour, as the old cards did. The old cards hid their
 * description on the back face (flip on hover); here it is always visible, for touch and keyboard.
 */
const CARDS = [
  { to: '/test-results', icon: FlaskConical, title: 'Test Results', text: 'View your test results with the lab name and date.', accent: 'accent-results' },
  { to: '/allergies', icon: FolderHeart, title: 'Health Summary', text: 'See your health issues, vital sign trends and allergies.', accent: 'accent-health' },
  { to: '/appointments', icon: CalendarDays, title: 'Appointments', text: 'Schedule, view, reschedule and cancel appointments.', accent: 'accent-appointments' },
  { to: '/messages/inbox', icon: Mail, title: 'Messages', text: 'Send and receive messages securely with your provider.', accent: 'accent-messages' },
  { to: '/prescriptions', icon: Pill, title: 'Prescriptions', text: 'View prescriptions and request prescription refills.', accent: 'accent-prescriptions' },
  { to: '/billing', icon: CreditCard, title: 'Billing', text: 'Pay bills online securely.', accent: 'accent-billing' },
  { to: '/video-consult', icon: Video, title: 'Video Consult', text: 'Video consulting at your convenience.', accent: 'accent-video' },
  { to: '/patient-education', icon: GraduationCap, title: 'Patient Education', text: 'Search trusted patient education material.', accent: 'accent-education' },
]

/** The areas this build shows (the Stage 5 cut leaves three, which fill one row on wide screens). */
export const cards = CARDS.filter((c) => pathEnabled(c.to))

/** The welcome line promises messages only when this build has a Messages page (Vimal's audit, 8017699378). */
export function welcomeLine(messages: boolean = pathEnabled('/messages/inbox')): string {
  return messages ? 'Your health, appointments and messages in one place.' : 'Your health and appointments in one place.'
}
