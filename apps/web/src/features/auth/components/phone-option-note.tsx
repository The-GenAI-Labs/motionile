export function PhoneOptionNote() {
  return (
    <section aria-labelledby="phone-option-heading" className="space-y-1 text-sm">
      <h3 id="phone-option-heading" className="font-medium">
        About signing in with a phone number
      </h3>
      <p className="text-muted-foreground">
        Codes for a phone number are sent over WhatsApp, never by SMS, and only to a number you
        verified. A phone number is still the weakest way to sign in: it can be taken over by a SIM
        swap or given to someone else after you change numbers. Keep a verified email address, and
        turn on two-step verification with an authenticator app for the strongest protection.
      </p>
    </section>
  );
}
