package health.shri.keycloak;

import jakarta.ws.rs.core.MultivaluedHashMap;
import jakarta.ws.rs.core.MultivaluedMap;
import java.util.List;
import org.keycloak.authentication.AuthenticationFlowContext;
import org.keycloak.authentication.authenticators.browser.AbstractUsernameFormAuthenticator;
import org.keycloak.authentication.authenticators.browser.UsernamePasswordForm;
import org.keycloak.models.KeycloakSession;
import org.keycloak.models.ModelDuplicateException;
import org.keycloak.models.RealmModel;
import org.keycloak.models.UserModel;
import org.keycloak.models.utils.KeycloakModelUtils;
import org.keycloak.services.managers.AuthenticationManager;

/**
 * Keycloak's username and password form, which also takes the mobile number on the patient's
 * chart (D147 (2)). A number that matches exactly one account signs in to that account with its
 * password. A number that matches none, or more than one, goes on as an unknown username: the
 * same "invalid login" page, after the same work (Keycloak hashes a dummy password), so neither
 * the page nor the time tells whether a number is known. A wrong password counts towards the
 * account's lockout as usual.
 *
 * <p>The number is patient data, so it is never logged or put in an event: the event's username
 * is the account's (one match) or {@link #NO_ACCOUNT}, and the attempted username that Keycloak
 * keeps for later pages is dropped after a failed number, so no later page shows which account a
 * number belongs to. A username or email that happens to look like a number signs in as before.
 */
public class MobileNumberPasswordForm extends UsernamePasswordForm {

    /** The account attribute core keeps equal to the chart's mobile number (E.164 digits). */
    public static final String ATTRIBUTE = "mobile_number";

    /** The username a number with no single account goes on with: never a valid username. */
    static final String NO_ACCOUNT = "<mobile number>";

    public MobileNumberPasswordForm(KeycloakSession session) {
        super(session);
    }

    @Override
    protected boolean validateForm(AuthenticationFlowContext context, MultivaluedMap<String, String> formData) {
        String typed = formData.getFirst(AuthenticationManager.FORM_USERNAME);
        String digits = MobileNumbers.normalize(typed);
        if (digits == null || isUserAlreadySetBeforeUsernamePasswordAuth(context)
                || isUsernameOrEmail(context, typed.trim())) {
            return super.validateForm(context, formData);
        }
        MultivaluedMap<String, String> resolved = new MultivaluedHashMap<>(formData);
        resolved.putSingle(AuthenticationManager.FORM_USERNAME, accountFor(context, digits));
        boolean valid = super.validateForm(context, resolved);
        if (!valid) {
            context.getAuthenticationSession().removeAuthNote(AbstractUsernameFormAuthenticator.ATTEMPTED_USERNAME);
        }
        return valid;
    }

    private static boolean isUsernameOrEmail(AuthenticationFlowContext context, String typed) {
        try {
            return KeycloakModelUtils.findUserByNameOrEmail(context.getSession(), context.getRealm(), typed) != null;
        } catch (ModelDuplicateException duplicate) {
            return true;  // Keycloak's own form reports it, as for any username
        }
    }

    /** The username of the one account with this number, or {@link #NO_ACCOUNT}. */
    private static String accountFor(AuthenticationFlowContext context, String digits) {
        KeycloakSession session = context.getSession();
        RealmModel realm = context.getRealm();
        List<UserModel> matches = session.users()
                .searchForUserByUserAttributeStream(realm, ATTRIBUTE, digits)
                .limit(2)
                .toList();
        return matches.size() == 1 ? matches.get(0).getUsername() : NO_ACCOUNT;
    }
}
