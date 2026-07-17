export interface AssetNode {
  key: string
  group_name: string
  parents: string[]
  children: string[]
  jobs: string[]
}

export interface PipelineRun {
  run_id: string
  job_name: string
  status: string
  tags: Record<string, string>
  start_time: number | null
  end_time: number | null
  create_timestamp: string | null
  novel_id: number | null
  asset_kind: string | null
  workflow_key: string | null
  chapter_number: number | null
  job_status: string | null
  asset_checkpoints?: PipelineCheckpointResponse | null
  resume_from_asset?: string | null
  skipped_assets?: string[]
  last_failed_asset?: string | null
}

export interface PipelineEvent {
  type: string
  step_key: string | null
  asset_key: string | null
  message: string
  level: string | null
  metadata: Record<string, unknown>
  timestamp: number | null
}

export interface PipelineJob {
  name: string
  description: string | null
  asset_selection: string[]
}

export interface TriggerRunResponse {
  run_id: string | null
  success: boolean
  status?: string
  request_id?: string | null
  event_id?: number | null
  asset_kind: string
  novel_id: number
  chapter_number: number | null
  resume_from_asset?: string | null
  skipped_assets?: string[]
  asset_checkpoints?: PipelineCheckpointResponse | null
}

export interface PipelineCheckpointOutput {
  id: number
  payload_hash: string | null
  serializer: string | null
  schema_version: string | null
}

export interface PipelineCheckpoint {
  novel_id: number
  asset_kind: string
  chapter_number: number
  dagster_asset_key: string
  status: string
  input_fingerprint: string
  dagster_run_id: string | null
  attempt_count: number
  error: string | null
  details: Record<string, unknown>
  output: PipelineCheckpointOutput | null
  started_at: string | null
  finished_at: string | null
  updated_at: string | null
  state_source?: string | null
  partition_key?: string | null
  source_trigger_version?: string | null
  materialized_data_version?: string | null
  deleted?: boolean
  freshness?: PipelineFreshness | null
}

export type PipelineFreshness =
  | boolean
  | string
  | {
      status?: string | null
      is_fresh?: boolean | null
      reason?: string | null
      age_seconds?: number | null
      max_lag_seconds?: number | null
      lag_seconds?: number | null
      evaluated_at?: string | null
    }

export interface PipelineCheckpointResponse {
  novel_id: number
  chapter_number: number | null
  asset_order: string[]
  summary: {
    total: number
    by_status: Record<string, number>
  }
  checkpoints: PipelineCheckpoint[]
  state_source?: string | null
  partition_key?: string | null
  source_trigger_version?: string | null
  materialized_data_version?: string | null
  deleted?: boolean
  freshness?: PipelineFreshness | null
}
