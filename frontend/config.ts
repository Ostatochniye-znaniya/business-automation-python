export const NEXT_PUBLIC_ADMIN_AUTH_BASE = process.env.NEXT_PUBLIC_ADMIN_AUTH_BASE?.trim() ?? "";
export const NEXT_PUBLIC_SERVICE_NAME = process.env.NEXT_PUBLIC_SERVICE_NAME?.trim() ?? "";

export const SSO_CONFIGURED =
  /^https:\/\/[^/\s]+/i.test(NEXT_PUBLIC_ADMIN_AUTH_BASE) && NEXT_PUBLIC_SERVICE_NAME.length > 0;
