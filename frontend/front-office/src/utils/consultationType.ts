import type { ConsultationType } from '../types/doctor'

/** How a doctor's consultation type reads on screen: "Video visit", never "Teleconsult" (Vimal 8146244042). */
export function consultationTypeLabel(type: ConsultationType | string | null | undefined): string {
  if (type === 'Outpatient + Teleconsult') return 'In person and video visits'
  if (type === 'Teleconsult only') return 'Video visits only'
  if (type === 'Outpatient') return 'In person'
  return type ?? ''
}
