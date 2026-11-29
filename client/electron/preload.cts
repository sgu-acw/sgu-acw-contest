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
  runPrecheck: () => ipcRenderer.invoke('precheck:run'),
  openScreenSettings: () => ipcRenderer.invoke('system:open-screen-settings'),
  openExternalUrl: (url: string) => ipcRenderer.invoke('system:open-external-url', { url }),
  bindAssistedOAuth: (payload: {
    consentAcceptedAt: string
    loginMethod?: 'qr'
    resumeSessionId?: string
    devStudentId?: string
    devDisplayName?: string
  }) => ipcRenderer.invoke('session:bind-assisted', payload),
  cancelWorkshopQr: () => ipcRenderer.invoke('session:cancel-workshop-qr'),
  onWorkshopQr: (listener: (qr: { svg: string; expiresAt: string }) => void) => {
    const wrapped = (_event: Electron.IpcRendererEvent, qr: { svg: string; expiresAt: string }) => listener(qr)
    ipcRenderer.on('session:workshop-qr', wrapped)
    return () => ipcRenderer.removeListener('session:workshop-qr', wrapped)
  },
  getContestPassword: () => ipcRenderer.invoke('session:get-contest-password'),
  copyContestPassword: () => ipcRenderer.invoke('session:copy-contest-password'),
  callProctor: (note?: string) => ipcRenderer.invoke('session:call-proctor', { note }),
  startStandalone: (payload: {
    teamCode: string
    teamName: string
    studentId: string
    displayName: string
    consentAcceptedAt: string
    emergencyPin?: string
  }) => ipcRenderer.invoke('session:start-standalone', payload),
  enterContestBrowser: (topOffset?: number) =>
    ipcRenderer.invoke('browser:enter', { topOffset }),
  setBrowserLayout: (payload: { visible?: boolean; topOffset?: number }) =>
    ipcRenderer.invoke('browser:layout', payload),
  browserAction: (action: 'back' | 'forward' | 'reload' | 'home') =>
    ipcRenderer.invoke('browser:action', { action }),
  retryReconnect: () => ipcRenderer.invoke('session:retry-reconnect'),
  unlockOfflineStandalone: (emergencyPin?: string) =>
    ipcRenderer.invoke('session:unlock-offline-standalone', { emergencyPin }),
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
