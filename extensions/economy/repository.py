from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from utils.orm_database.repository import BaseRepository

from .models import MAX_BET_OPTIONS, MAX_TRANSACTION_AMOUNT, BetOption, BetPool, BetWager, EconomyWallet

__all__ = ["EconomyRepository", "GamblingRepository"]


def _get_upsert_insert(session: AsyncSession) -> Any | None:
    """Return the dialect-specific INSERT constructor supporting on_conflict_do_update."""
    bind = session.get_bind()
    dialect_name = bind.dialect.name if bind is not None else ""
    if dialect_name == "postgresql":
        return pg_insert
    if dialect_name == "sqlite":
        return sqlite_insert
    return None


async def _atomic_deduct_wallet(session: AsyncSession, user_id: int, guild_id: int, amount: int) -> bool:
    """Atomically deduct balance from a wallet only when balance >= amount."""
    stmt = (
        update(EconomyWallet)
        .where(
            EconomyWallet.user_id == user_id,
            EconomyWallet.guild_id == guild_id,
            EconomyWallet.balance >= amount,
        )
        .values(balance=EconomyWallet.balance - amount)
    )
    result = await session.execute(stmt)
    rowcount = getattr(result, "rowcount", 0)
    return bool(rowcount and rowcount > 0)


async def _atomic_credit_wallet(session: AsyncSession, user_id: int, guild_id: int, amount: int) -> int:
    """Atomically credit a wallet using single-statement SQL UPSERT (or UPDATE + INSERT fallback)."""
    upsert = _get_upsert_insert(session)
    if upsert is not None:
        stmt = (
            upsert(EconomyWallet)
            .values(user_id=user_id, guild_id=guild_id, balance=amount)
            .on_conflict_do_update(
                index_elements=["user_id", "guild_id"],
                set_={"balance": EconomyWallet.balance + amount},
            )
        )
        await session.execute(stmt)
    else:
        upd = (
            update(EconomyWallet)
            .where(EconomyWallet.user_id == user_id, EconomyWallet.guild_id == guild_id)
            .values(balance=EconomyWallet.balance + amount)
        )
        res = await session.execute(upd)
        if not getattr(res, "rowcount", 0):
            session.add(EconomyWallet(user_id=user_id, guild_id=guild_id, balance=amount))
            await session.flush()

    bal_stmt = select(EconomyWallet.balance).where(
        EconomyWallet.user_id == user_id,
        EconomyWallet.guild_id == guild_id,
    )
    new_balance = (await session.execute(bal_stmt)).scalar_one_or_none()
    return new_balance if new_balance is not None else 0


async def _atomic_set_wallet(session: AsyncSession, user_id: int, guild_id: int, amount: int) -> int:
    """Atomically set a wallet's balance using single-statement SQL UPSERT (or UPDATE + INSERT fallback)."""
    upsert = _get_upsert_insert(session)
    if upsert is not None:
        stmt = (
            upsert(EconomyWallet)
            .values(user_id=user_id, guild_id=guild_id, balance=amount)
            .on_conflict_do_update(
                index_elements=["user_id", "guild_id"],
                set_={"balance": amount},
            )
        )
        await session.execute(stmt)
    else:
        upd = (
            update(EconomyWallet)
            .where(EconomyWallet.user_id == user_id, EconomyWallet.guild_id == guild_id)
            .values(balance=amount)
        )
        res = await session.execute(upd)
        if not getattr(res, "rowcount", 0):
            session.add(EconomyWallet(user_id=user_id, guild_id=guild_id, balance=amount))
            await session.flush()
    return amount


class EconomyRepository(BaseRepository):
    """Repository for economy wallet operations."""

    async def get_balance(self, user_id: int, guild_id: int) -> int:
        """
        Get the current balance for a user in a guild.

        :param user_id: The ID of the user.
        :param guild_id: The ID of the guild.
        :return: Current balance (0 if no wallet exists).
        """
        async with self.session() as session:
            stmt = select(EconomyWallet.balance).where(
                EconomyWallet.user_id == user_id,
                EconomyWallet.guild_id == guild_id,
            )
            result = (await session.execute(stmt)).scalar_one_or_none()
            return result if result is not None else 0

    async def add_balance(self, user_id: int, guild_id: int, amount: int) -> int:
        """
        Atomically add Dragon Scales to a user's wallet in a guild.

        :param user_id: The ID of the user.
        :param guild_id: The ID of the guild.
        :param amount: Amount to add (must be >= 0).
        :return: New balance.
        :raises ValueError: If amount is negative.
        """
        if amount < 0:
            raise ValueError("Amount cannot be negative")

        async with self.session() as session:
            return await _atomic_credit_wallet(session, user_id, guild_id, amount)

    async def remove_balance(self, user_id: int, guild_id: int, amount: int) -> bool:
        """
        Atomically remove Dragon Scales from a user's wallet if sufficient funds exist.

        :param user_id: The ID of the user.
        :param guild_id: The ID of the guild.
        :param amount: Amount to remove (must be > 0 to succeed).
        :return: True if deducted successfully, False otherwise without modifying balance.
        :raises ValueError: If amount is negative.
        """
        if amount < 0:
            raise ValueError("Amount cannot be negative")
        if amount == 0:
            return False

        async with self.session() as session:
            return await _atomic_deduct_wallet(session, user_id, guild_id, amount)

    async def set_balance(self, user_id: int, guild_id: int, amount: int) -> int:
        """
        Atomically set a user's wallet balance in a guild.

        :param user_id: The ID of the user.
        :param guild_id: The ID of the guild.
        :param amount: New balance (must be >= 0).
        :return: New balance.
        :raises ValueError: If amount is negative.
        """
        if amount < 0:
            raise ValueError("Amount cannot be negative")

        async with self.session() as session:
            return await _atomic_set_wallet(session, user_id, guild_id, amount)

    async def transfer_balance(self, sender_id: int, receiver_id: int, guild_id: int, amount: int) -> bool:
        """
        Atomically transfer Dragon Scales between two users in the same guild.

        :param sender_id: The ID of the sending user.
        :param receiver_id: The ID of the receiving user.
        :param guild_id: The ID of the guild.
        :param amount: Amount to transfer (must be > 0 and <= MAX_TRANSACTION_AMOUNT).
        :return: True if transferred successfully, False if invalid or insufficient funds.
        """
        if amount <= 0 or amount > MAX_TRANSACTION_AMOUNT or sender_id == receiver_id:
            return False

        async with self.session() as session:
            if not await _atomic_deduct_wallet(session, sender_id, guild_id, amount):
                return False
            await _atomic_credit_wallet(session, receiver_id, guild_id, amount)
            return True

    async def get_leaderboard(self, guild_id: int, limit: int = 10) -> Sequence[EconomyWallet]:
        """
        Get the top richest wallets in a guild ordered by balance descending.

        :param guild_id: The ID of the guild.
        :param limit: Maximum number of entries to return.
        :return: Sequence of EconomyWallet models with balance > 0.
        """
        async with self.session() as session:
            stmt = (
                select(EconomyWallet)
                .where(
                    EconomyWallet.guild_id == guild_id,
                    EconomyWallet.balance > 0,
                )
                .order_by(EconomyWallet.balance.desc())
                .limit(limit)
            )
            result = (await session.execute(stmt)).scalars().all()
            return result


class GamblingRepository(BaseRepository):
    """Repository for prediction bet pools and wagers."""

    async def _credit_wallet(self, session: AsyncSession, user_id: int, guild_id: int, amount: int) -> None:
        """Atomically credit a user's wallet within an active session."""
        if amount <= 0:
            return
        await _atomic_credit_wallet(session, user_id, guild_id, amount)

    async def _deduct_wallet_balance(self, session: AsyncSession, user_id: int, guild_id: int, amount: int) -> bool:
        """Atomically deduct balance from user's wallet if sufficient."""
        return await _atomic_deduct_wallet(session, user_id, guild_id, amount)

    async def _apply_wager(
        self,
        session: AsyncSession,
        pool_id: int,
        user_id: int,
        guild_id: int,
        choice: str,
        amount: int,
        existing: BetWager | None,
    ) -> None:
        """Atomically create a new wager or increment an existing wager."""
        if existing is not None:
            stmt = update(BetWager).where(BetWager.id == existing.id).values(amount=BetWager.amount + amount)
            await session.execute(stmt)
            return

        upsert = _get_upsert_insert(session)
        if upsert is not None:
            stmt = (
                upsert(BetWager)
                .values(
                    pool_id=pool_id,
                    user_id=user_id,
                    guild_id=guild_id,
                    choice=choice,
                    amount=amount,
                )
                .on_conflict_do_update(
                    index_elements=["pool_id", "user_id"],
                    set_={"amount": BetWager.amount + amount},
                )
            )
            await session.execute(stmt)
            return

        session.add(
            BetWager(
                pool_id=pool_id,
                user_id=user_id,
                guild_id=guild_id,
                choice=choice,
                amount=amount,
            )
        )

    async def _refund_wagers(self, session: AsyncSession, guild_id: int, wagers: Sequence[BetWager]) -> None:
        """Refund all wagers to their respective users."""
        for wager in wagers:
            await self._credit_wallet(session, wager.user_id, guild_id, wager.amount)

    async def _distribute_payouts(
        self,
        session: AsyncSession,
        guild_id: int,
        winning_wagers: Sequence[BetWager],
        total_pool: int,
        winning_side_total: int,
    ) -> dict[int, int]:
        """Distribute proportional payouts to winning wagers."""
        payouts: dict[int, int] = {}
        for wager in winning_wagers:
            payout = (wager.amount * total_pool) // winning_side_total
            if payout > 0:
                await self._credit_wallet(session, wager.user_id, guild_id, payout)
                payouts[wager.user_id] = payouts.get(wager.user_id, 0) + payout
        return payouts

    def _is_pool_expired(self, pool: BetPool) -> bool:
        """Check if a bet pool's lock deadline has passed."""
        if pool.locks_at is None:
            return False
        now = datetime.now(UTC)
        locks_at = pool.locks_at
        if locks_at.tzinfo is None:
            locks_at = locks_at.replace(tzinfo=UTC)
        else:
            locks_at = locks_at.astimezone(UTC)
        return now >= locks_at

    def _check_pool_accepts_options(self, pool: BetPool | None) -> str | None:
        """Check whether a pool can accept new options, returning an error message if not."""
        if pool is None or not pool.is_open:
            return "Bet pool not found or closed."
        if self._is_pool_expired(pool):
            pool.is_locked = True
            return "Betting is locked for this pool."
        if pool.is_locked:
            return "Betting is locked for this pool."
        if not pool.allow_custom_options:
            return "Custom options are not allowed for this pool."
        return None

    def _check_pool_accepts_wagers(self, pool: BetPool | None) -> bool:
        """Check whether a pool can accept new wagers."""
        if pool is None or not pool.is_open:
            return False
        if self._is_pool_expired(pool):
            pool.is_locked = True
            return False
        return not pool.is_locked

    def _can_user_wager_on_choice(self, existing: BetWager | None, choice: str) -> bool:
        """Return False if user already wagered on a different choice."""
        if existing is not None and existing.choice.casefold() != choice.casefold():
            return False
        return True

    def _find_matching_option(self, existing_opts: Sequence[BetOption], clean_label: str) -> BetOption | None:
        """Find an existing option matching clean_label case-insensitively."""
        target = clean_label.casefold()
        return next((opt for opt in existing_opts if opt.label.casefold() == target), None)

    async def create_bet_pool(
        self,
        guild_id: int,
        creator_id: int,
        title: str,
        options: Sequence[str] | None = None,
        allow_custom_options: bool = True,
        locks_at: datetime | None = None,
        channel_id: int | None = None,
        message_id: int | None = None,
        **kwargs: Any,
    ) -> BetPool:
        """Create a new open bet pool with optional initial options."""
        clean_title = title.strip()
        if options is None and "option_a" in kwargs and "option_b" in kwargs:
            options = [str(kwargs["option_a"]), str(kwargs["option_b"])]
        opt_list = [o.strip() for o in options] if options else []
        if not opt_list:
            allow_custom_options = True
        if locks_at is not None:
            locks_at = locks_at.replace(tzinfo=UTC) if locks_at.tzinfo is None else locks_at.astimezone(UTC)

        async with self.session() as session:
            pool = BetPool(
                guild_id=guild_id,
                channel_id=channel_id,
                message_id=message_id,
                creator_id=creator_id,
                title=clean_title,
                allow_custom_options=allow_custom_options,
                is_open=True,
                is_locked=False,
                locks_at=locks_at,
                winning_option=None,
            )
            session.add(pool)
            await session.flush()

            seen: set[str] = set()
            for label in opt_list[:MAX_BET_OPTIONS]:
                if label and label.casefold() not in seen:
                    seen.add(label.casefold())
                    session.add(
                        BetOption(
                            pool_id=pool.id,
                            label=label[:100],
                            creator_id=creator_id,
                        )
                    )
            await session.flush()
            return pool

    async def set_pool_message(self, pool_id: int, guild_id: int, channel_id: int, message_id: int) -> bool:
        """Save the Discord channel and message IDs for a bet pool."""
        async with self.session() as session:
            stmt = select(BetPool).where(
                BetPool.id == pool_id,
                BetPool.guild_id == guild_id,
            )
            pool = (await session.execute(stmt)).scalar_one_or_none()
            if pool is None:
                return False
            pool.channel_id = channel_id
            pool.message_id = message_id
            return True

    async def get_bet_pool(self, pool_id: int, guild_id: int) -> BetPool | None:
        """Get a bet pool by ID and guild ID."""
        async with self.session() as session:
            stmt = select(BetPool).where(
                BetPool.id == pool_id,
                BetPool.guild_id == guild_id,
            )
            return (await session.execute(stmt)).scalar_one_or_none()

    async def get_open_bet_pools(self, guild_id: int) -> Sequence[BetPool]:
        """Get all open bet pools in a guild ordered by ID descending."""
        async with self.session() as session:
            stmt = (
                select(BetPool)
                .where(
                    BetPool.guild_id == guild_id,
                    BetPool.is_open.is_(True),
                )
                .order_by(BetPool.id.desc())
            )
            return (await session.execute(stmt)).scalars().all()

    async def get_all_open_bet_pools(self) -> Sequence[BetPool]:
        """Get all open bet pools across all guilds ordered by ID descending."""
        async with self.session() as session:
            stmt = select(BetPool).where(BetPool.is_open.is_(True)).order_by(BetPool.id.desc())
            return (await session.execute(stmt)).scalars().all()

    async def get_pool_options(self, pool_id: int) -> Sequence[BetOption]:
        """Get all options for a bet pool ordered by ID ascending."""
        async with self.session() as session:
            stmt = select(BetOption).where(BetOption.pool_id == pool_id).order_by(BetOption.id.asc())
            return (await session.execute(stmt)).scalars().all()

    async def get_pool_wagers(self, pool_id: int, guild_id: int) -> Sequence[BetWager]:
        """Get all wagers for a pool."""
        async with self.session() as session:
            stmt = select(BetWager).where(
                BetWager.pool_id == pool_id,
                BetWager.guild_id == guild_id,
            )
            return (await session.execute(stmt)).scalars().all()

    async def add_bet_option(
        self, pool_id: int, guild_id: int, creator_id: int, label: str
    ) -> tuple[bool, BetOption | None, str]:
        """
        Add a custom option to an open, unlocked bet pool.

        Returns (success, option_model, message).
        If an option with the same label already exists, returns that option.
        """
        clean_label = label.strip()
        if not clean_label or len(clean_label) > 100:
            return False, None, "Option label must be between 1 and 100 characters."

        async with self.session() as session:
            stmt_pool = select(BetPool).where(
                BetPool.id == pool_id,
                BetPool.guild_id == guild_id,
            )
            pool = (await session.execute(stmt_pool)).scalar_one_or_none()
            err = self._check_pool_accepts_options(pool)
            if err:
                return False, None, err

            stmt_opts = select(BetOption).where(BetOption.pool_id == pool_id)
            existing_opts = (await session.execute(stmt_opts)).scalars().all()

            matching_opt = self._find_matching_option(existing_opts, clean_label)
            if matching_opt is not None:
                return True, matching_opt, "Option already exists."

            if len(existing_opts) >= MAX_BET_OPTIONS:
                return False, None, f"Maximum of {MAX_BET_OPTIONS} options reached."

            new_opt = BetOption(pool_id=pool_id, label=clean_label, creator_id=creator_id)
            session.add(new_opt)
            await session.flush()
            return True, new_opt, "Option added successfully."

    def _validate_option_wager_input(self, label: str, amount: int) -> tuple[str | None, str | None]:
        """Validate option label and wager amount, returning (clean_label, error_message)."""
        clean_label = label.strip()
        if not clean_label or len(clean_label) > 100:
            return None, "Option label must be between 1 and 100 characters."
        if amount <= 0 or amount > MAX_TRANSACTION_AMOUNT:
            return None, f"Wager amount must be between 1 and {MAX_TRANSACTION_AMOUNT:,}."
        return clean_label, None

    async def _get_or_create_bet_option(
        self,
        session: AsyncSession,
        pool_id: int,
        user_id: int,
        clean_label: str,
        matching_opt: BetOption | None,
    ) -> BetOption:
        """Return matching_opt if present, otherwise insert and flush a new BetOption."""
        if matching_opt is not None:
            return matching_opt
        target_opt = BetOption(pool_id=pool_id, label=clean_label, creator_id=user_id)
        session.add(target_opt)
        await session.flush()
        return target_opt

    async def add_option_and_place_wager(
        self,
        pool_id: int,
        user_id: int,
        guild_id: int,
        label: str,
        amount: int,
    ) -> tuple[bool, BetOption | None, str]:
        """
        Atomically validate pool/options/wager/balance, deduct funds, create option if new, and place wager.

        Prevents 0-balance or conflicting-wager users from inserting options into a bet pool.
        """
        clean_label, input_err = self._validate_option_wager_input(label, amount)
        if input_err is not None or clean_label is None:
            return False, None, input_err or "Invalid input."

        async with self.session() as session:
            pool = (
                await session.execute(select(BetPool).where(BetPool.id == pool_id, BetPool.guild_id == guild_id))
            ).scalar_one_or_none()
            pool_err = self._check_pool_accepts_options(pool)
            if pool_err:
                return False, None, pool_err

            existing_opts = (
                (await session.execute(select(BetOption).where(BetOption.pool_id == pool_id))).scalars().all()
            )
            matching_opt = self._find_matching_option(existing_opts, clean_label)
            if matching_opt is None and len(existing_opts) >= MAX_BET_OPTIONS:
                return False, None, f"Maximum of {MAX_BET_OPTIONS} options reached."

            canonical_label = matching_opt.label if matching_opt is not None else clean_label
            existing = (
                await session.execute(select(BetWager).where(BetWager.pool_id == pool_id, BetWager.user_id == user_id))
            ).scalar_one_or_none()
            if existing is not None and not self._can_user_wager_on_choice(existing, canonical_label):
                return (
                    False,
                    None,
                    f"You have already wagered on '{existing.choice}'. You cannot bet on multiple options.",
                )

            if not await self._deduct_wallet_balance(session, user_id, guild_id, amount):
                return False, None, "You do not have enough Dragon Scales."

            target_opt = await self._get_or_create_bet_option(session, pool_id, user_id, clean_label, matching_opt)
            await self._apply_wager(session, pool_id, user_id, guild_id, target_opt.label, amount, existing)
            return True, target_opt, "Option added and wager placed successfully."

    async def place_wager(self, pool_id: int, user_id: int, guild_id: int, choice: str, amount: int) -> bool:
        """
        Atomically place a wager on an open, unlocked bet pool.

        Validates amount > 0, option existence, and single-option-per-user constraint.
        """
        clean_choice = choice.strip()
        if amount <= 0 or amount > MAX_TRANSACTION_AMOUNT or not clean_choice:
            return False

        async with self.session() as session:
            stmt_pool = select(BetPool).where(
                BetPool.id == pool_id,
                BetPool.guild_id == guild_id,
            )
            pool = (await session.execute(stmt_pool)).scalar_one_or_none()
            if not self._check_pool_accepts_wagers(pool):
                return False

            stmt_opts = select(BetOption).where(BetOption.pool_id == pool_id)
            existing_opts = (await session.execute(stmt_opts)).scalars().all()
            matching_opt = self._find_matching_option(existing_opts, clean_choice)
            if matching_opt is None:
                return False

            canonical_choice = matching_opt.label
            stmt_wager = select(BetWager).where(
                BetWager.pool_id == pool_id,
                BetWager.user_id == user_id,
            )
            existing = (await session.execute(stmt_wager)).scalar_one_or_none()
            if not self._can_user_wager_on_choice(existing, canonical_choice):
                return False

            if not await self._deduct_wallet_balance(session, user_id, guild_id, amount):
                return False

            await self._apply_wager(session, pool_id, user_id, guild_id, canonical_choice, amount, existing)
            return True

    async def lock_bet_pool(self, pool_id: int, guild_id: int) -> bool:
        """Atomically lock an open bet pool against further wagering."""
        async with self.session() as session:
            stmt = (
                update(BetPool)
                .where(
                    BetPool.id == pool_id,
                    BetPool.guild_id == guild_id,
                    BetPool.is_open.is_(True),
                    BetPool.is_locked.is_(False),
                )
                .values(is_locked=True)
            )
            res = await session.execute(stmt)
            rowcount = getattr(res, "rowcount", 0)
            return bool(rowcount and rowcount > 0)

    async def auto_lock_expired_pools(self) -> Sequence[BetPool]:
        """Find and lock all open, unlocked pools whose locks_at timestamp has passed."""
        now = datetime.now(UTC)
        async with self.session() as session:
            stmt = select(BetPool).where(
                BetPool.is_open.is_(True),
                BetPool.is_locked.is_(False),
                BetPool.locks_at.is_not(None),
                BetPool.locks_at <= now,
            )
            expired_pools = (await session.execute(stmt)).scalars().all()
            for pool in expired_pools:
                pool.is_locked = True
            return expired_pools

    async def resolve_bet_pool(self, pool_id: int, guild_id: int, winning_choice: str) -> dict[int, int] | None:
        """
        Atomically resolve a bet pool, paying out winners or refunding if no winners.

        :return: Mapping of user_id to payout amount, {} if refunded due to zero winners,
                 or None if pool not found or already closed.
        """
        clean_choice = winning_choice.strip()
        if not clean_choice:
            return None

        async with self.session() as session:
            stmt_close = (
                update(BetPool)
                .where(
                    BetPool.id == pool_id,
                    BetPool.guild_id == guild_id,
                    BetPool.is_open.is_(True),
                )
                .values(is_open=False, is_locked=True, winning_option=clean_choice)
            )
            res = await session.execute(stmt_close)
            if not getattr(res, "rowcount", 0):
                return None

            stmt_wagers = select(BetWager).where(
                BetWager.pool_id == pool_id,
                BetWager.guild_id == guild_id,
            )
            wagers = (await session.execute(stmt_wagers)).scalars().all()

            winning_wagers = [w for w in wagers if w.choice.casefold() == clean_choice.casefold()]
            winning_side_total = sum(w.amount for w in winning_wagers)
            if winning_side_total == 0:
                await self._refund_wagers(session, guild_id, wagers)
                return {}

            total_pool = sum(w.amount for w in wagers)
            return await self._distribute_payouts(session, guild_id, winning_wagers, total_pool, winning_side_total)

    async def cancel_bet_pool(self, pool_id: int, guild_id: int) -> bool:
        """
        Atomically cancel an open bet pool and refund all wagers.

        :return: True if successfully cancelled, False if pool not found or already closed.
        """
        async with self.session() as session:
            stmt_cancel = (
                update(BetPool)
                .where(
                    BetPool.id == pool_id,
                    BetPool.guild_id == guild_id,
                    BetPool.is_open.is_(True),
                )
                .values(is_open=False, is_locked=True, winning_option="CANCELLED")
            )
            res = await session.execute(stmt_cancel)
            if not getattr(res, "rowcount", 0):
                return False

            stmt_wagers = select(BetWager).where(
                BetWager.pool_id == pool_id,
                BetWager.guild_id == guild_id,
            )
            wagers = (await session.execute(stmt_wagers)).scalars().all()
            await self._refund_wagers(session, guild_id, wagers)
            return True
