package health.shri.keycloak;

import java.util.regex.Pattern;

/**
 * A typed mobile number as the E.164 digits without the "+" ("14085550142"), the form core
 * copies to the account's {@code mobile_number} attribute. The same rule as core's
 * {@code normalize_mobile} (backend/app/core/portal_demo_sign_in.py): digits only, a 10-digit
 * number read as a U.S. one. Anything else is no number.
 */
public final class MobileNumbers {

    private static final Pattern TYPED = Pattern.compile("\\+?[0-9 ().-]{10,25}");
    private static final Pattern E164_DIGITS = Pattern.compile("[1-9][0-9]{7,14}");

    private MobileNumbers() {
    }

    /** The E.164 digits of a typed number, or null when it isn't one. */
    public static String normalize(String typed) {
        if (typed == null) {
            return null;
        }
        String trimmed = typed.trim();
        if (!TYPED.matcher(trimmed).matches()) {
            return null;
        }
        String digits = trimmed.replaceAll("[^0-9]", "");
        if (digits.length() == 10) {
            digits = "1" + digits;
        }
        return E164_DIGITS.matcher(digits).matches() ? digits : null;
    }
}
