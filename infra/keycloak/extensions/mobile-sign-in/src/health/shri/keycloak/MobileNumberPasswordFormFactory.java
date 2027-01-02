package health.shri.keycloak;

import org.keycloak.authentication.Authenticator;
import org.keycloak.authentication.authenticators.browser.UsernamePasswordFormFactory;
import org.keycloak.models.KeycloakSession;

/** Registers {@link MobileNumberPasswordForm}; everything else is Keycloak's own form's. */
public class MobileNumberPasswordFormFactory extends UsernamePasswordFormFactory {

    public static final String PROVIDER_ID = "shri-mobile-number-password-form";

    @Override
    public Authenticator create(KeycloakSession session) {
        return new MobileNumberPasswordForm(session);
    }

    @Override
    public String getId() {
        return PROVIDER_ID;
    }

    @Override
    public String getDisplayType() {
        return "Username, email or mobile number, and password";
    }

    @Override
    public String getHelpText() {
        return "Keycloak's username and password form; also takes the mobile number on the account (D147).";
    }
}
