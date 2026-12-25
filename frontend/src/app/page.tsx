"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth";
import { Scale } from "lucide-react";

export default function HomePage() {
  const { user, loading } = useAuth();
  const router = useRouter();

  useEffect(() => {
    if (!loading) {
      router.replace(user ? "/cases" : "/login");
    }
  }, [loading, user, router]);

  return (
    <div className="min-h-screen flex items-center justify-center bg-[#F4F5F7]">
      <div className="flex flex-col items-center gap-3 text-slate-600">
        <Scale className="w-8 h-8 text-navy-900 animate-pulse" />
        <p className="text-sm font-medium">Loading Vaidh Legal Workspace…</p>
      </div>
    </div>
  );
}
