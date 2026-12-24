<script lang="ts">
  import { onMount } from 'svelte';
  import { api, type AdminUserItem } from '$lib/api';
  import { currentUser } from '$lib/stores/auth';
  import { toast } from '$lib/stores/toast';
  import { runAction } from '$lib/utils/action';
  import { formatDateTime } from './format';

  let users: AdminUserItem[] = [];
  let updatingUserId: string | null = null;
  let confirmDeleteUser: AdminUserItem | null = null;
  let deletingUser = false;

  export async function refresh() {
    const { data } = await api.GET('/api/v1/admin/users');
    if (data) users = data.items;
  }

  async function toggleDisabled(user: AdminUserItem) {
    updatingUserId = user.id;
    const disable = !user.is_disabled;
    const saved = await runAction(
      api.PATCH('/api/v1/admin/users/{user_id}', {
        params: { path: { user_id: user.id } },
        body: { is_disabled: disable }
      }),
      `Could not update ${user.email}`
    );
    if (saved) toast.success(`${disable ? 'Disabled' : 'Re-enabled'} account ${user.email}.`);
    await refresh();
    updatingUserId = null;
  }

  async function deleteUser() {
    if (!confirmDeleteUser) return;
    const { id, email } = confirmDeleteUser;
    deletingUser = true;
    const deleted = await runAction(
      api.DELETE('/api/v1/admin/users/{user_id}', { params: { path: { user_id: id } } }),
      `Could not delete ${email}`
    );
    if (deleted) {
      toast.success(`Permanently deleted ${email} and all associated user data.`);
      confirmDeleteUser = null;
      await refresh();
    }
    deletingUser = false;
  }

  onMount(refresh);
</script>

<div class="glass-card p-6 space-y-4">
  <div>
    <h3 class="text-base font-bold text-white">User Management</h3>
    <p class="text-xs text-slate-400 mt-0.5">
      Disable accounts or permanently delete users and all their tracking data.
    </p>
  </div>

  {#if users.length > 0}
    <div class="space-y-2">
      {#each users as user (user.id)}
        {@const isSelf = $currentUser?.id === user.id}
        <div class="glass-inset p-3 text-xs flex flex-col sm:flex-row sm:items-center justify-between gap-2">
          <div class="space-y-1">
            <div class="flex items-center gap-2 flex-wrap">
              <span class="font-semibold text-white">{user.email}</span>
              {#if user.display_name}
                <span class="text-slate-400">({user.display_name})</span>
              {/if}
              {#if user.is_admin}
                <span class="font-bold uppercase px-1.5 py-0.5 rounded text-[10px] bg-sky-500/15 text-sky-300 border border-sky-400/35">
                  Admin
                </span>
              {/if}
              {#if isSelf}
                <span class="meta-chip !py-0.5 !px-1.5 !text-[10px] uppercase font-bold">
                  You
                </span>
              {/if}
              {#if user.is_disabled}
                <span class="font-bold uppercase px-1.5 py-0.5 rounded text-[10px] bg-rose-500/15 text-rose-300 border border-rose-400/35">
                  Disabled
                </span>
              {/if}
            </div>
            <div class="text-[11px] text-slate-500 font-mono">
              Created: {formatDateTime(user.created_at)} · Last seen: {formatDateTime(user.last_seen_at)}
            </div>
          </div>

          {#if !isSelf}
            <div class="flex items-center gap-2">
              <button
                type="button"
                disabled={updatingUserId === user.id}
                on:click={() => toggleDisabled(user)}
                class="glass-control !h-8 !px-2.5 !text-[11px] disabled:opacity-50"
              >
                {updatingUserId === user.id
                  ? 'Saving...'
                  : user.is_disabled
                    ? 'Enable'
                    : 'Disable'}
              </button>
              <button
                type="button"
                on:click={() => (confirmDeleteUser = user)}
                class="glass-control !h-8 !px-2.5 !text-[11px] !border-rose-500/35 !text-rose-300 hover:!bg-rose-500/20"
              >
                Delete
              </button>
            </div>
          {/if}
        </div>
      {/each}
    </div>
  {:else}
    <p class="text-xs text-slate-500">No users registered yet.</p>
  {/if}

  {#if confirmDeleteUser}
    <div
      class="p-4 rounded-[12px] bg-rose-950/50 border border-rose-500/50 space-y-3"
      role="alertdialog"
      aria-labelledby="delete-user-title"
    >
      <div class="space-y-1">
        <h4 id="delete-user-title" class="text-sm font-bold text-rose-200">
          Permanently Delete User?
        </h4>
        <p class="text-xs text-rose-100/90 leading-relaxed">
          This deletion is permanent and cannot be undone. All library entries, watch history,
          ratings, lists, and imports for <span class="font-mono font-semibold">{confirmDeleteUser.email}</span>
          will be permanently removed. If Cloudflare Access still allows this email, a fresh empty
          user will be created on next login.
        </p>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <button
          type="button"
          disabled={deletingUser}
          on:click={deleteUser}
          class="px-3 py-1.5 rounded-[8px] text-xs font-semibold bg-rose-600 hover:bg-rose-500 text-white disabled:opacity-50"
        >
          {deletingUser ? 'Deleting...' : 'Yes, Permanently Delete User'}
        </button>
        <button
          type="button"
          disabled={deletingUser}
          on:click={() => (confirmDeleteUser = null)}
          class="glass-control !h-8 !px-3 !text-xs"
        >
          Cancel
        </button>
      </div>
    </div>
  {/if}
</div>
