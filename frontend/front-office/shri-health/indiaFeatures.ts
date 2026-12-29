/**
 * India-era front-office features (Vimal 8146244042, provisional): inpatients, beds and admissions;
 * Guest Pass, Enquiry & Estimate and MLC. Each sits behind a switch that stays off, and with it off
 * the menu hides it and its addresses lead to Not found.
 */
const on = (value: string | undefined) => value === 'on'

/** Inpatients, beds, Admit and Discharge: VITE_FEATURE_INPATIENTS. */
export const inpatientsOn = (env: Record<string, string | undefined> = import.meta.env) => on(env.VITE_FEATURE_INPATIENTS)

/** Guest Pass, Enquiry & Estimate and MLC: VITE_FEATURE_INDIA_SERVICES. */
export const indiaServicesOn = (env: Record<string, string | undefined> = import.meta.env) => on(env.VITE_FEATURE_INDIA_SERVICES)
