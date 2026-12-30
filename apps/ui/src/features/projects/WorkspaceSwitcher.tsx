import { useState } from 'react'
import { useNavigate } from 'react-router'
import { ChevronsUpDown, Pencil, Plus } from 'lucide-react'
import { api } from '@/lib/api'
import { useStore } from '@/lib/store'
import { cn } from '@/lib/cn'
import { Button } from '@/components/ui/button'
import { FieldError, Hint, Input, Label } from '@/components/ui/fields'
import { Dialog, Menu, MenuContent, MenuItem, MenuLabel, MenuRadioGroup, MenuRadioItem, MenuSeparator, MenuTrigger, Tooltip } from '@/components/ui/overlays'

/** The first letter of a workspace's name, on a small tile: how the menu tells workspaces apart. */
function WorkspaceTile({ name, className }: { name: string; className?: string }) {
  return (
    <span aria-hidden className={cn('flex size-7 shrink-0 items-center justify-center rounded-md bg-green text-xs font-semibold text-paper', className)}>
      {(name.trim()[0] ?? '?').toUpperCase()}
    </span>
  )
}

/**
 * The workspace dropdown under the logo. Lists every workspace with the current one ticked;
 * choosing another shows only its projects and conversations. Also renames the current
 * workspace and makes a new one (with its first project).
 */
export function WorkspaceSwitcher({ collapsed = false }: { collapsed?: boolean }) {
  const navigate = useNavigate()
  const workspaces = useStore((s) => s.workspaces)
  const currentId = useStore((s) => s.ui.workspaceId)
  const current = workspaces.find((w) => w.id === currentId)
  const [creating, setCreating] = useState(false)
  const [renaming, setRenaming] = useState(false)

  if (!current) return null

  const choose = async (id: string) => {
    if (id === current.id) return
    navigate('/') // a page of the workspace that was shown would point at nothing
    await api.workspaces.switchTo(id)
  }

  const trigger = collapsed ? (
    <button className="flex size-10 items-center justify-center rounded-lg transition-colors duration-(--duration-micro) hover:bg-white/70" aria-label={`Workspace: ${current.name}. Change workspace`}>
      <WorkspaceTile name={current.name} />
    </button>
  ) : (
    <button
      className="group/ws flex h-12 w-full items-center gap-2.5 rounded-lg border border-line bg-white/70 pl-2 pr-2.5 text-left shadow-[0_1px_2px_rgba(22,33,27,0.05)] transition-[background-color,border-color,box-shadow] duration-(--duration-micro) ease-(--ease-out) hover:border-line-strong hover:bg-white hover:shadow-[0_2px_6px_rgba(22,33,27,0.07)] data-[state=open]:border-line-strong data-[state=open]:bg-white"
      aria-label={`Workspace: ${current.name}. Change workspace`}
    >
      <WorkspaceTile name={current.name} />
      <span className="flex min-w-0 flex-1 flex-col leading-tight">
        <span className="label-mono text-2xs">Workspace</span>
        <span className="truncate text-sm font-medium text-ink" title={current.name}>{current.name}</span>
      </span>
      <ChevronsUpDown className="size-4 shrink-0 text-ink-50 transition-colors duration-(--duration-micro) group-hover/ws:text-ink" aria-hidden />
    </button>
  )

  return (
    <>
      <Menu>
        {collapsed ? (
          <Tooltip content={current.name} side="right">
            <MenuTrigger asChild>{trigger}</MenuTrigger>
          </Tooltip>
        ) : (
          <MenuTrigger asChild>{trigger}</MenuTrigger>
        )}
        <MenuContent align="start" side={collapsed ? 'right' : 'bottom'} className="w-60">
          <MenuLabel>Workspaces</MenuLabel>
          <MenuRadioGroup value={current.id} onValueChange={(id) => void choose(id)}>
            {workspaces.map((w) => (
              <MenuRadioItem key={w.id} value={w.id} className="gap-2">
                <span className="truncate" title={w.name}>{w.name}</span>
              </MenuRadioItem>
            ))}
          </MenuRadioGroup>
          <MenuSeparator />
          <MenuItem icon={<Pencil />} onSelect={() => setRenaming(true)}>Rename workspace…</MenuItem>
          <MenuItem icon={<Plus />} onSelect={() => setCreating(true)}>New workspace</MenuItem>
        </MenuContent>
      </Menu>
      <CreateWorkspaceDialog open={creating} onOpenChange={setCreating} />
      <RenameWorkspaceDialog open={renaming} onOpenChange={setRenaming} workspaceId={current.id} name={current.name} />
    </>
  )
}

/* ---------------- New workspace ---------------- */

/** Two names: the workspace's and its first project's. The new workspace opens on that project. */
export function CreateWorkspaceDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const navigate = useNavigate()
  const [name, setName] = useState('')
  const [project, setProject] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  // A fresh form each time the dialog opens: reset during render when `open` flips, not in an effect.
  const [wasOpen, setWasOpen] = useState(open)
  if (open !== wasOpen) {
    setWasOpen(open)
    if (open) {
      setName('')
      setProject('')
      setError(null)
      setBusy(false)
    }
  }

  const ready = !!name.trim() && !!project.trim() && !busy
  const submit = async () => {
    if (!ready) return
    setBusy(true)
    setError(null)
    try {
      const made = await api.workspaces.create({ name, firstProjectName: project })
      onOpenChange(false)
      navigate(`/projects/${made.projectId}`)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'The workspace was not created.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      width="sm"
      title="New workspace"
      description="A workspace keeps its own projects and conversations. Nothing in it shows in your other workspaces."
      footer={
        <>
          <Button variant="ghost" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button variant="primary" onClick={submit} disabled={!ready}>Create workspace</Button>
        </>
      }
    >
      <form
        className="flex flex-col gap-5"
        onSubmit={(e) => {
          e.preventDefault()
          void submit()
        }}
      >
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="workspace-name">Workspace name</Label>
          <Input
            id="workspace-name"
            autoFocus
            value={name}
            onChange={(e) => {
              setName(e.target.value)
              setError(null)
            }}
            placeholder="For example, Clients"
            maxLength={80}
            autoComplete="off"
            aria-invalid={!!error || undefined}
          />
          {error ? <FieldError>{error}</FieldError> : <Hint>You can rename it at any time.</Hint>}
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="workspace-first-project">First project name</Label>
          <Input
            id="workspace-first-project"
            value={project}
            onChange={(e) => setProject(e.target.value)}
            placeholder="For example, Harbourline lease review"
            maxLength={80}
            autoComplete="off"
          />
          <Hint>Sensitive, like every new project. You can add more projects later.</Hint>
        </div>
        <button type="submit" hidden />
      </form>
    </Dialog>
  )
}

/* ---------------- Rename workspace ---------------- */

export function RenameWorkspaceDialog({ open, onOpenChange, workspaceId, name: currentName }: { open: boolean; onOpenChange: (o: boolean) => void; workspaceId: string; name: string }) {
  const [name, setName] = useState(currentName)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const [wasOpen, setWasOpen] = useState(open)
  if (open !== wasOpen) {
    setWasOpen(open)
    if (open) {
      setName(currentName)
      setError(null)
      setBusy(false)
    }
  }

  const changed = name.trim() !== currentName
  const ready = !!name.trim() && changed && !busy
  const submit = async () => {
    if (!ready) return
    setBusy(true)
    try {
      await api.workspaces.rename(workspaceId, name)
      onOpenChange(false)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'The workspace was not renamed.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      width="sm"
      title="Rename workspace"
      footer={
        <>
          <Button variant="ghost" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button variant="primary" onClick={submit} disabled={!ready}>Rename</Button>
        </>
      }
    >
      <form
        className="flex flex-col gap-1.5"
        onSubmit={(e) => {
          e.preventDefault()
          void submit()
        }}
      >
        <Label htmlFor="workspace-rename">Workspace name</Label>
        <Input
          id="workspace-rename"
          autoFocus
          value={name}
          onChange={(e) => {
            setName(e.target.value)
            setError(null)
          }}
          maxLength={80}
          autoComplete="off"
          aria-invalid={!!error || undefined}
        />
        {error && <FieldError>{error}</FieldError>}
      </form>
    </Dialog>
  )
}
