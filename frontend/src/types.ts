export interface TokenResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
  username: string;
}

export interface EventRecord {
  id: string;
  title: string;
  start_time: string | null;
  end_time: string | null;
  location: string | null;
  source_type: string;
  source_text: string | null;
  image_object_key: string | null;
  image_url: string | null;
  notes: string | null;
  status: string;
  authority_level: "low" | "medium" | "high" | string;
  is_hard_ddl: boolean;
  estimated_minutes: number;
  actual_minutes: number | null;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface StreamMetrics {
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  retry_count?: number;
  validation_errors?: string[];
  executed_nodes: string[];
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  imagePreviewUrl?: string;
  activeNode?: string | null;
  eventCreated?: EventRecord | null;
  metrics?: StreamMetrics | null;
  error?: string | null;
  isStreaming?: boolean;
}