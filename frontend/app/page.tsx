"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { useUser } from "@/contexts/UserContext";
import { homeFor } from "@/lib/session";

export default function Home() {
  const user = useUser();
  const router = useRouter();
  useEffect(() => router.replace(homeFor(user)), [router, user]);
  return null;
}
