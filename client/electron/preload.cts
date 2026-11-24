import { contextBridge, ipcRenderer } from 'electron'

const api = {
  platform: process.platform,
  listPublicContests: (apiBaseUrl: string) =>
    ipcRenderer.invoke('policy:list-public', { apiBaseUrl }),
  fetchPolicyOnline: (apiBaseUrl: string, contestSlug: string) =>
    ipcRenderer.invoke('policy:fetch-online', { apiBaseUrl, contestSlug }),
  importPolicyFile: () => ipcRenderer.invoke('policy:import-file'),
  checkResumableSession: (contestId: string) =>
    ipcRenderer.invoke('session:check-resumable', { contestId }),
  bindAssistedOAuth: (payload: {
    consentAcceptedAt: string
    resumeSessionId?: string
    devStudentId?: string
    devDisplayName?: string
  }) => ipcRenderer.invoke('session:bind-assisted', payload),
  startStandalone: (payload: {
    teamCode: string
    teamName: string
    studentId: string
    displayName: string
    consentAcceptedAt: string
    emergencyPin?: string
  }) => ipcRenderer.invoke('session:start-standalone', payload),
  verifyEmergencyPin: (pin: string) => ipcRenderer.invoke('session:verify-pin', { pin }),
  exportReport: () => ipcRenderer.invoke('session:export-report'),
  requestSafeExit: (pin?: string) => ipcRenderer.invoke('session:safe-exit', { pin }),
  getRuntimeState: () => ipcRenderer.invoke('session:get-state'),
  onStateUpdate: (listener: (state: unknown) => void) => {
    const wrapped = (_event: Electron.IpcRendererEvent, data: unknown) => listener(data)
    ipcRenderer.on('session:state-updated', wrapped)
    return () => ipcRenderer.removeListener('session:state-updated', wrapped)
  },
}

contextBridge.exposeInMainWorld('contestClient', api)
