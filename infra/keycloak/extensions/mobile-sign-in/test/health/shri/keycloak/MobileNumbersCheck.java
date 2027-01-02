package health.shri.keycloak;

/**
 * Runs in the image build (no test framework needed, and none is shipped): the same cases as
 * core's test_a_number_becomes_e164_digits and test_anything_else_is_no_number, so the two
 * normalizers can't drift apart. Any mismatch fails the build.
 */
public final class MobileNumbersCheck {

    private static int failures;

    public static void main(String[] args) {
        same("(408) 555-0142", "14085550142");
        same("408-555-0142", "14085550142");
        same("408.555.0142", "14085550142");
        same("+14085550142", "14085550142");
        same("+1 408 555 0142", "14085550142");
        same("1 (408) 555-0142", "14085550142");
        same("+44 20 7946 0958", "442079460958");
        same(" 408 555 0142 ", "14085550142");
        for (String typed : new String[] {"", "555-0142", "0408 555 0142 99", "408-555-01x2",
                "+0 408 555 0142", "+1234567890123456", "4085550142;--", "patient1",
                "linda.thompson@patients.shri-ai.org", null}) {
            same(typed, null);
        }
        if (failures > 0) {
            throw new AssertionError(failures + " mobile number case(s) failed");
        }
        System.out.println("mobile numbers: all cases pass");
    }

    private static void same(String typed, String expected) {
        String actual = MobileNumbers.normalize(typed);
        if (expected == null ? actual != null : !expected.equals(actual)) {
            failures++;
            System.out.println("case " + failures + " failed");  // never the number itself
        }
    }
}
