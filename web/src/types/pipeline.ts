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
  chapter_number: number | null
  job_status: string | null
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
  run_id: string
  success: boolean
  asset_kind: string
  novel_id: number
  chapter_number: number | null
}
