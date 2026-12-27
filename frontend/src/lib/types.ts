export type DietaryPreference = "veg" | "jain" | "eggetarian" | "nonveg";

export interface UserProfile {
  id: string;
  email: string;
  full_name: string | null;
  city: string;
  delivery_address: string | null;
  dietary_preference: DietaryPreference;
  allergens: string[];
  default_budget_inr: number;
  created_at: string;
  updated_at: string;
}

export interface AuthTokenResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
  user: UserProfile;
}

export interface RegisterPayload {
  email: string;
  password: string;
  full_name?: string | null;
  city: string;
  delivery_address?: string | null;
  dietary_preference: DietaryPreference;
  allergens: string[];
  default_budget_inr: number;
}

export interface ToolTraceEntry {
  tool_name: string;
  input_summary?: Record<string, unknown>;
  status: "running" | "success" | "error";
  result_summary?: string;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  tool_trace: ToolTraceEntry[];
  created_at: string;
}

export interface ConversationSummary {
  id: string;
  title: string;
  awaiting_clarification: boolean;
  awaiting_user_approval: boolean;
  pending_confirmation_id: string | null;
  order_id: string | null;
  created_at: string;
  updated_at: string;
}

export interface ConversationDetail extends ConversationSummary {
  session_constraints: Record<string, unknown>;
  selected_restaurant: Record<string, unknown> | null;
  selected_dishes: Record<string, unknown>[];
  cart_summary: CartSummaryLike | null;
  pending_high_value_confirmation: boolean;
  messages: ChatMessage[];
}

export interface CartItem {
  id: string;
  dish_id: string;
  dish_name: string;
  veg_type: string;
  jain_friendly: boolean;
  allergens: string[];
  quantity: number;
  unit_price_snapshot: number;
  line_subtotal: number;
}

export interface CartResponse {
  id: string;
  user_id: string;
  restaurant_id: string | null;
  restaurant_name: string | null;
  status: string;
  item_count: number;
  subtotal: number;
  items: CartItem[];
  updated_at: string;
}

export interface CartSummaryLike {
  restaurant_id?: string | null;
  restaurant_name?: string | null;
  item_count?: number;
  subtotal?: number;
  items?: Array<{
    dish_id?: string;
    dish_name?: string;
    quantity?: number;
    unit_price?: number;
    line_total?: number;
  }>;
}

export interface ApprovalPreview {
  confirmation_id: string;
  expires_at: string;
  subtotal: number;
  delivery_fee: number;
  total_amount: number;
  estimated_eta_minutes: number;
  requires_additional_confirmation: boolean;
  additional_confirmation_reason?: string | null;
  restaurant_name?: string | null;
  items?: Array<{
    dish_id: string;
    dish_name: string;
    quantity: number;
    unit_price: number;
    line_total: number;
  }>;
}

export interface OrderPlacedEvent {
  order_id: string;
  status: string;
  total_amount: number;
  restaurant_name?: string;
}

export interface ChatSSEEvent {
  event:
    | "tool_start"
    | "tool_result"
    | "clarification"
    | "approval_required"
    | "order_placed"
    | "token"
    | "error"
    | "done"
    | string;
  data: Record<string, unknown>;
}
