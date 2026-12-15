import { handleUpload, type HandleUploadBody } from "@vercel/blob/client";
import { NextResponse } from "next/server";

const API_BASE = (process.env.NEXT_PUBLIC_API_URL || "").replace(/\/$/, "");

const ALLOWED_CONTENT_TYPES = [
  "application/pdf",
  "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  "application/vnd.ms-excel.sheet.macroEnabled.12",
  "text/csv",
  "application/octet-stream",
];

async function requireSession(
  request: Request
): Promise<{ authorization: string; role: string }> {
  const authorization = request.headers.get("authorization") || "";
  if (!authorization.startsWith("Bearer ")) {
    throw new Error("Missing bearer token");
  }
  if (!API_BASE) {
    throw new Error("NEXT_PUBLIC_API_URL is not configured");
  }
  const response = await fetch(`${API_BASE}/auth/me`, {
    headers: { Authorization: authorization },
    cache: "no-store",
  });
  if (!response.ok) {
    throw new Error("Not authenticated");
  }
  const user = await response.json();
  return { authorization, role: String(user?.role ?? "") };
}

/**
 * Issues short-lived Vercel Blob client tokens so browsers can upload large
 * CAM/lease PDFs directly to Blob, bypassing the 4.5 MB function body limit.
 */
export async function POST(request: Request): Promise<NextResponse> {
  const body = (await request.json()) as HandleUploadBody;

  try {
    const session = await requireSession(request);

    const jsonResponse = await handleUpload({
      body,
      request,
      onBeforeGenerateToken: async (pathname, clientPayload) => {
        if (session.role === "viewer") {
          throw new Error("Read-only accounts cannot upload files");
        }
        const payload = clientPayload ? JSON.parse(clientPayload) : {};
        const storeId = Number(payload?.storeId);
        if (!Number.isInteger(storeId) || storeId <= 0) {
          throw new Error("Invalid store id");
        }
        if (
          !pathname.startsWith(`stores/${storeId}/`) ||
          pathname.includes("..") ||
          !/^stores\/\d+\/[^/]+$/.test(pathname)
        ) {
          throw new Error("Pathname is outside the store prefix");
        }

        const storeResponse = await fetch(`${API_BASE}/stores/${storeId}`, {
          headers: { Authorization: session.authorization },
          cache: "no-store",
        });
        if (!storeResponse.ok) {
          throw new Error("Store is not accessible for this user");
        }

        return {
          allowedContentTypes: ALLOWED_CONTENT_TYPES,
          maximumSizeInBytes: 25 * 1024 * 1024,
          addRandomSuffix: false,
          allowOverwrite: false,
        };
      },
      // Registration happens from the browser immediately after upload; the
      // callback is intentionally a no-op so local/preview uploads still work.
      onUploadCompleted: async () => {},
    });

    return NextResponse.json(jsonResponse, {
      headers: { "Cache-Control": "no-store" },
    });
  } catch (error) {
    return NextResponse.json(
      { error: (error as Error).message },
      // Blob retries 5xx; a 400 tells it this token request is invalid.
      { status: 400, headers: { "Cache-Control": "no-store" } }
    );
  }
}
