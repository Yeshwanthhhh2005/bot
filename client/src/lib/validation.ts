import { z } from "zod";

export const createProjectSchema = z.object({
  name: z.string().min(1, "Project name is required").max(100, "Project name too long"),
  description: z.string().max(500, "Description too long").optional(),
});

export const uploadDocumentSchema = z.object({
  files: z.array(z.instanceof(File)).min(1, "Select at least one file"),
});

export const webhookSchema = z.object({
  name: z.string().min(1, "Webhook name is required").max(100),
  url: z.string().url("Must be a valid URL").startsWith("http", "URL must use http or https"),
  trigger: z.string().min(1, "Select a trigger type"),
});

export const apiKeySchema = z.object({
  name: z.string().min(1, "API key name is required").max(50, "Name too long"),
});

export const teamInviteSchema = z.object({
  email: z.string().email("Enter a valid email address"),
  role: z.enum(["admin", "editor", "viewer"], { required_error: "Select a role" }),
});

export const customActionSchema = z.object({
  name: z.string().min(1, "Action name is required").max(100),
  description: z.string().min(1, "Description is required").max(500),
  webhook_url: z.string().url("Must be a valid URL"),
});

export const contactSchema = z.object({
  email: z.string().email("Enter a valid email").optional().or(z.literal("")),
  phone: z.string().max(20).optional().or(z.literal("")),
  name: z.string().max(100).optional().or(z.literal("")),
});

/** Helper: validate data against a schema, return { success, data, errors } */
export function validate<T>(schema: z.ZodSchema<T>, data: unknown): {
  success: boolean;
  data?: T;
  errors?: Record<string, string>;
} {
  const result = schema.safeParse(data);
  if (result.success) {
    return { success: true, data: result.data };
  }
  const errors: Record<string, string> = {};
  for (const issue of result.error.issues) {
    const key = issue.path.join(".");
    if (!errors[key]) errors[key] = issue.message;
  }
  return { success: false, errors };
}
